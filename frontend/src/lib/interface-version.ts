// The version of this interface build, which every request to the backend
// carries in INTERFACE_VERSION_HEADER. The backend refuses a request that
// can change something unless the header names its own version, so nothing
// is changed from a page loaded before the unit was updated, which keeps
// running the old code; reads are answered whatever the header says.
//
// The version is the frontend's package.json version, written into the
// bundle when it is built, never asked of the backend: a page from an older
// build keeps sending the older version. package.json and the superproject's
// VERSION, which the backend reads, are set to the same release in the
// release commit, and interface-version.test.ts checks that they agree.
//
// No Svelte or SvelteKit imports, so the module runs in the Node test project.
//
// Version: 0.5.0

import { version } from '../../package.json';

export const INTERFACE_VERSION_HEADER = 'X-Captua-Interface-Version';
export const INTERFACE_VERSION: string = version;
