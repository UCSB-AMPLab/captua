// Spanish message catalogue — the source catalogue. `en.ts` is typed against
// the keys of this object, so adding, renaming or removing a key here makes
// `npm run check` fail until the English catalogue matches.
//
// Conventions:
//   - Keys follow `area_element` (e.g. `login_remember_me`, `nav_overview`,
//     `status_approved`).
//   - One complete message per key: components never concatenate fragments.
//     A message that needs parameters is a function:
//     `cameras_detected: (n: number) => n === 1 ? '1 cámara' : `${n} cámaras``.
//   - Language-dependent logic (plurals, gender agreement) lives in the
//     entry, never in the component.
//   - Text that is the same in every language (brand names, acronyms, units)
//     is not catalogued: it stays in the component.
//
// The entries live in part files under es/, one per group of the sections
// below; this file assembles them in order with object spread, so the
// catalogue has the keys in the order of the parts. A key defined in two
// parts fails catalogue-parts.test.ts.
//
// Version: 0.5.0

import { common } from './es/common';
import { settings } from './es/settings';
import { quickScan } from './es/quick-scan';
import { projects } from './es/projects';
import { capture } from './es/capture';
import { offsiteDelivery } from './es/offsite-delivery';
import { cola } from './es/cola';
import { unit } from './es/unit';
import { network } from './es/network';
import { adoptionOffsite } from './es/adoption-offsite';

export const es = {
	...common,
	...settings,
	...quickScan,
	...projects,
	...capture,
	...offsiteDelivery,
	...cola,
	...unit,
	...network,
	...adoptionOffsite
};
