"""
This module deals with the page roles stored in the camera registry
(CameraRegistryRolesMixin): the role each body holds, the pair last
confirmed together (set_roles, get_role_record, get_confirmed_pair), and the
alignment a body was last recorded with in the camera set-up against that
pair (set_alignment, get_alignment). Every write goes through
CameraRegistry._mutate, under the registry's write lock in
capture.camera_registry.

Its tests are in backend/tests/unit (test_camera_roles_store.py,
test_camera_roles_route.py, test_alignment_routes.py); run them with pytest
from backend/.

Version: 0.5.0
"""

from datetime import datetime, timezone
from typing import Dict, Optional


def _check_role_pair(left_hardware_id, right_hardware_id) -> None:
    """Raise ValueError for set_roles' pair when an id is empty or not a string, or both are the same."""
    for hw_id in (left_hardware_id, right_hardware_id):
        if not isinstance(hw_id, str) or not hw_id:
            raise ValueError(f"a hardware id must be a non-empty string; got {hw_id!r}")
    if left_hardware_id == right_hardware_id:
        raise ValueError(f"one body cannot hold both roles: {left_hardware_id}")


class CameraRegistryRolesMixin:
    """The page roles, the confirmed pair and the alignment of CameraRegistry."""

    # The role a body has, and the pair last confirmed together, are read
    # here and evaluated by capture.camera_roles. set_roles writes them; a
    # record written before NEH-342 has none, so every key is optional and a
    # missing one reads as None.
    ROLE_RECORD_KEYS = ("role", "role_confirmed_at", "usb_port_at_confirmation")

    # Every key set_roles writes on a body's record, and clears from a record
    # that loses its role.
    ROLE_WRITE_KEYS = ("role", "role_confirmed_at", "role_confirmed_by", "usb_port_at_confirmation")

    def set_roles(
        self,
        left_hardware_id: str,
        right_hardware_id: str,
        *,
        ports: Dict[str, Optional[str]],
        backend: str,
        confirmed_by: str,
    ) -> None:
        """Store the roles the operator confirmed for a pair of bodies (NEH-342).

        One _mutate, so one replace of cameras.json, does all of this: it
        writes role "left" on the first body's record and "right" on the
        second's, each with the time of confirmation (UTC, ISO 8601), the
        username that confirmed it and the body's USB socket at that time;
        it removes the role keys from every other record that held "left"
        or "right", so no two records hold the same role; and it stores the
        pair under the top-level "confirmed_pair" key. An absent body keeps
        the rest of its record. No other key of any record changes.

        Args:
            left_hardware_id: The body that photographs the left page.
            right_hardware_id: The body that photographs the right page.
            ports: The USB socket of each body, keyed "left" and "right";
                a missing or None value is stored as None.
            backend: The name of the active camera backend.
            confirmed_by: The username of the operator who confirmed.

        Raises:
            ValueError: an id is empty or not a string, or both are the same.
            KeyError: an id is not a camera the registry knows about. The
                caller registers a new body first.
        """
        _check_role_pair(left_hardware_id, right_hardware_id)

        chosen = {"left": left_hardware_id, "right": right_hardware_id}
        socket = {role: (ports or {}).get(role) for role in chosen}

        def change(cameras: Dict) -> None:
            records = cameras["cameras"]
            for hw_id in chosen.values():
                if hw_id not in records:
                    raise KeyError(hw_id)
            now = datetime.now(timezone.utc).isoformat()
            for hw_id, record in records.items():
                if hw_id not in chosen.values() and record.get("role") in chosen:
                    for key in self.ROLE_WRITE_KEYS:
                        record.pop(key, None)
            for role, hw_id in chosen.items():
                records[hw_id].update({
                    "role": role,
                    "role_confirmed_at": now,
                    "role_confirmed_by": confirmed_by,
                    "usb_port_at_confirmation": socket[role],
                })
            cameras["confirmed_pair"] = {
                "left": left_hardware_id,
                "right": right_hardware_id,
                "ports": dict(socket),
                "backend": backend,
                "confirmed_at": now,
                "confirmed_by": confirmed_by,
            }

        self._mutate(change)

    def get_role_record(self, hardware_id: str) -> Dict:
        """The role fields stored for this body, each None when absent.

        A body the registry does not know has a record of three Nones.
        """
        camera = self.cameras.get("cameras", {}).get(hardware_id) or {}
        return {key: camera.get(key) for key in self.ROLE_RECORD_KEYS}

    def get_role_records(self, hardware_ids) -> Dict[str, Dict]:
        """get_role_record for each of these hardware ids, keyed by id."""
        return {hw_id: self.get_role_record(hw_id) for hw_id in hardware_ids}

    def get_confirmed_pair(self) -> Optional[Dict[str, str]]:
        """The pair last confirmed together, {"left": hw_id, "right": hw_id}.

        None when the file holds no pair, or holds one that is not two
        non-empty hardware ids under "left" and "right".
        """
        pair = self.cameras.get("confirmed_pair")
        if not isinstance(pair, dict):
            return None
        left, right = pair.get("left"), pair.get("right")
        if not (isinstance(left, str) and left and isinstance(right, str) and right):
            return None
        return {"left": left, "right": right}

    def get_confirmed_pair_at(self) -> Optional[datetime]:
        """When the operator last confirmed the pair (set_roles), as an aware UTC datetime.

        None when no pair is stored, or its time is missing or unreadable.
        The focal length warnings (app.core.focal_length) take it as the
        earliest a volume's start can be.
        """
        if self.get_confirmed_pair() is None:
            return None
        value = self.cameras.get("confirmed_pair", {}).get("confirmed_at")
        if not isinstance(value, str):
            return None
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)

    # The alignment a body was last recorded with in the camera set-up
    # (NEH-462), under the key "alignment" of its record: the readings of the
    # alignment card (capture.alignment_card.summary), when, by whom, the page
    # role the body held and the pair confirmed at the time.
    # capture.camera_alignment evaluates it against the pair confirmed now.
    ALIGNMENT_KEY = "alignment"

    def set_alignment(
        self,
        hardware_id: str,
        readings: Dict,
        *,
        role: str,
        pair: Dict[str, str],
        recorded_by: str,
    ) -> Dict:
        """Store the alignment recorded for this body, replacing the one before.

        One _mutate. The time of recording (UTC, ISO 8601) is written with
        the readings. Returns the stored value.

        Raises:
            KeyError: hardware_id is not a camera the registry knows about.
        """
        value = {
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "recorded_by": recorded_by,
            "role": role,
            "pair": {"left": pair.get("left"), "right": pair.get("right")},
            "readings": readings,
        }

        def change(cameras: Dict) -> None:
            if hardware_id not in cameras["cameras"]:
                raise KeyError(hardware_id)
            cameras["cameras"][hardware_id][self.ALIGNMENT_KEY] = value

        self._mutate(change)
        return value

    def get_alignment(self, hardware_id: str) -> Optional[Dict]:
        """The alignment recorded for this body, or None when none is."""
        camera = self.cameras.get("cameras", {}).get(hardware_id) or {}
        value = camera.get(self.ALIGNMENT_KEY)
        return value if isinstance(value, dict) else None
