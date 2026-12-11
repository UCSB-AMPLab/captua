// Set-up for every test, browser and node. The interface uses nothing from a
// successful answer unless its X-Captua-Backend-Version names this build's
// own version (src/lib/backend-version.ts), as the backend states it on
// every answer. So every Response a test builds carries that header with
// INTERFACE_VERSION, as the backend's test client sends the interface's
// version by default (backend/tests/conftest.py); a test that needs an
// answer of another release sets the header to another value or deletes it
// from the answer's headers. The page's refusal of the backend, which lasts
// until the page is reloaded, is lowered before each test.
//
// Version: 0.5.0
import { beforeEach } from 'vitest';
import { resetBackendChanged } from './src/lib/backend-version';
import { BACKEND_VERSION_HEADER, INTERFACE_VERSION } from './src/lib/interface-version';

const BaseResponse = globalThis.Response;

class AnswerOfThisBuild extends BaseResponse {
	constructor(body?: BodyInit | null, init?: ResponseInit) {
		const headers = new Headers(init?.headers);
		if (!headers.has(BACKEND_VERSION_HEADER))
			headers.set(BACKEND_VERSION_HEADER, INTERFACE_VERSION);
		super(body, { ...init, headers });
	}
}

globalThis.Response = AnswerOfThisBuild as typeof Response;

beforeEach(() => resetBackendChanged());
