// Where the guided tour puts its box next to the highlighted control.
//
// The unit's screen is 800x480, so the box often cannot sit on the side a
// step asks for: clamping it inside the viewport can push it back over the
// control it is pointing at, which then cannot be seen or tapped. When that
// happens the other sides and the corners are tried before giving up. The
// highlighted area can be most of the screen (the camera pictures, the page
// list); the box then goes over the part of it that hides least.
//
// `avoid` is a control the box must leave free whatever the step points at:
// the capture button.
//
// Pure, so that the placement can be tested without a browser.
//
// Version: 0.5.1

export type TourSide = 'top' | 'bottom' | 'left' | 'right';

export type TourRect = { top: number; left: number; width: number; height: number };

export type TourPlacement = { left: number; top: number; side: TourSide | null };

const OPPOSITE: Record<TourSide, TourSide> = {
	top: 'bottom',
	bottom: 'top',
	left: 'right',
	right: 'left'
};

// The highlight is drawn 4px outside the control (GuidedTour .tour-spot),
// so the box has to clear that ring as well.
const SPOT_PAD = 4;

// On the left and right the box starts a little above the control, so that
// its title lines up with the control rather than its middle.
const SIDE_LIFT = 40;

function raw(rect: TourRect, side: TourSide, boxW: number, boxH: number, gap: number) {
	switch (side) {
		case 'left':
			return { left: rect.left - boxW - gap, top: rect.top - SIDE_LIFT };
		case 'right':
			return { left: rect.left + rect.width + gap, top: rect.top - SIDE_LIFT };
		case 'top':
			return { left: rect.left, top: rect.top - boxH - gap };
		case 'bottom':
			return { left: rect.left, top: rect.top + rect.height + gap };
	}
}

function clamp(
	p: { left: number; top: number },
	boxW: number,
	boxH: number,
	viewW: number,
	viewH: number,
	gap: number
) {
	return {
		left: Math.max(gap, Math.min(p.left, viewW - boxW - gap)),
		top: Math.max(gap, Math.min(p.top, viewH - boxH - gap))
	};
}

/** The area, in square pixels, that the box would cover of a control and its ring. */
function covered(p: { left: number; top: number }, boxW: number, boxH: number, r: TourRect) {
	const w =
		Math.min(p.left + boxW, r.left + r.width + SPOT_PAD) - Math.max(p.left, r.left - SPOT_PAD);
	const h = Math.min(p.top + boxH, r.top + r.height + SPOT_PAD) - Math.max(p.top, r.top - SPOT_PAD);
	return w > 0 && h > 0 ? w * h : 0;
}

/**
 * Position of the tour box: the first place that leaves the control and
 * `avoid` free, trying the side the step asks for, the opposite one, the
 * other two and the screen's corners, nearest first; or else the one that covers least of
 * `avoid`, then of the control. Without a target it is centred at the bottom.
 */
export function placeTourBox(
	rect: TourRect | null,
	side: TourSide,
	box: { width: number; height: number },
	view: { width: number; height: number },
	gap = 12,
	avoid: TourRect | null = null
): TourPlacement {
	const { width: boxW, height: boxH } = box;
	const { width: viewW, height: viewH } = view;

	if (!rect) {
		return {
			left: Math.max(gap, (viewW - boxW) / 2),
			top: Math.max(gap, viewH - boxH - gap * 2),
			side: null
		};
	}

	const others = (Object.keys(OPPOSITE) as TourSide[]).filter(
		(s) => s !== side && s !== OPPOSITE[side]
	);
	const right = viewW - boxW - gap;
	const bottom = viewH - boxH - gap;
	const centre = { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 };
	const distance = (p: { left: number; top: number }) =>
		Math.hypot(p.left + boxW / 2 - centre.x, p.top + boxH / 2 - centre.y);
	const corners = [
		{ left: right, top: bottom },
		{ left: gap, top: bottom },
		{ left: right, top: gap },
		{ left: gap, top: gap }
	].sort((a, b) => distance(a) - distance(b));
	const places: TourPlacement[] = [
		...[side, OPPOSITE[side], ...others].map((s) => ({
			...clamp(raw(rect, s, boxW, boxH, gap), boxW, boxH, viewW, viewH, gap),
			side: s
		})),
		...corners.map((p) => ({ ...clamp(p, boxW, boxH, viewW, viewH, gap), side: null }))
	];

	let best = places[0];
	let bestCost = [Infinity, Infinity];
	for (const place of places) {
		const cost = [avoid ? covered(place, boxW, boxH, avoid) : 0, covered(place, boxW, boxH, rect)];
		if (cost[0] < bestCost[0] || (cost[0] === bestCost[0] && cost[1] < bestCost[1])) {
			best = place;
			bestCost = cost;
		}
	}
	return best;
}
