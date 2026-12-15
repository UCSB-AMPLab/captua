// English message catalogue. Typed against the keys of `es.ts` (see
// `Messages` in `index.ts`): a missing or extra key here is a type error in
// `npm run check`.
//
// The entries live in part files under en/, the same parts as es/, each
// typed against its Spanish part; this file assembles them in order with
// object spread. A key defined in two parts fails catalogue-parts.test.ts.
//
// Version: 0.5.0

import type { Messages } from './index';
import { common } from './en/common';
import { settings } from './en/settings';
import { quickScan } from './en/quick-scan';
import { projects } from './en/projects';
import { capture } from './en/capture';
import { offsiteDelivery } from './en/offsite-delivery';
import { cola } from './en/cola';
import { unit } from './en/unit';
import { network } from './en/network';
import { adoptionOffsite } from './en/adoption-offsite';

export const en: Messages = {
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
