# ChatGPT account sign-in through a local callback

[OpenDive](../../README.md) · [Open questions](../design/open-questions.md)

**December 15, 2026 · Implementation note · macOS**

**OpenDive signs in with ChatGPT through a Codex-style OAuth client and a local loopback callback.** The browser goes to `https://auth.openai.com/oauth/authorize` with client `app_EMoamEEZ73f0CkXaXp7hrann`, redirect `http://127.0.0.1:1455/auth/callback` (falling back to `1457`), PKCE and state, and the scope set `openid profile email offline_access api.connectors.read api.connectors.invoke`. OpenDive receives the code on its loopback listener, exchanges it at `https://auth.openai.com/oauth/token`, verifies the returned ID token against the published JWKS, and stores the connection in `~/Library/Application Support/OpenDive/chatgpt/`.

## Flow

1. **Start the listener.** Bind an IPv4 loopback listener on `127.0.0.1` at port `1455`, falling back to `1457` if that port is unavailable, and use `http://127.0.0.1:<port>/auth/callback` as `redirect_uri`. The listener starts before the browser opens.
2. **Authorize.** Generate a fresh `state` and PKCE verifier for every attempt. Send `response_type=code`, `client_id=app_EMoamEEZ73f0CkXaXp7hrann`, `redirect_uri`, the scope set above, `state`, `code_challenge_method=S256`, `code_challenge`, `id_token_add_organizations=true`, `codex_cli_simplified_flow=true` and `originator=codex_cli_rs`. The flow uses neither an OIDC `nonce` nor a `resource` parameter, and OpenDive does not send `id_token_hint`.
3. **Receive the callback.** Accept only `GET /auth/callback` with `Host: 127.0.0.1:<port>`. Compare `state` in constant time; also accept the `.onboarding_entrypoint=life_sciences` suffix that the auth service can append. Unrelated loopback requests receive 400 or 404 and do not consume the attempt. A valid callback receives a small "Return to OpenDive" page.
4. **Exchange and verify.** POST the code as a form to `https://auth.openai.com/oauth/token` with `grant_type=authorization_code`, the `client_id`, `code`, `code_verifier` and `redirect_uri`. The response carries `access_token`, `refresh_token` and `id_token`. OpenDive derives expiry, scopes and subject from the access token claims, then verifies the ID token before storing anything: RS256 signature against the JWKS, issuer `https://auth.openai.com`, audience `app_EMoamEEZ73f0CkXaXp7hrann`, `exp`, `iat`, `nbf` and `sub`. On a returning sign-in, the validated `sub` must match the saved profile.
5. **Keep it fresh.** Refresh is a JSON POST to `https://auth.openai.com/oauth/token` with `grant_type=refresh_token`, the `client_id`, `refresh_token` and `refresh_reason=proactive_expiry`. OpenDive serializes refreshes and refreshes within five minutes of expiry. A new access token (and any rotated refresh or ID token) is saved as a pending checkpoint before identity verification; if the response omits `id_token`, OpenDive binds the new access-token subject to the saved profile. Temporary JWKS failures keep the checkpoint for a retry. Refresh errors that invalidate the session mark it as needing sign-in again and clear local credentials.
6. **Sign out.** POST JSON to `https://auth.openai.com/oauth/revoke` with `token`, `token_type_hint=refresh_token` and the `client_id` (falling back to the access token and `access_token` hint if no refresh token exists). Clear local access, refresh and ID tokens whether or not remote revocation succeeds; keep the subject/identity binding for a later sign-in. If remote revocation fails, report that it was not confirmed.

## What OpenDive stores

| File | Contents |
| --- | --- |
| `~/Library/Application Support/OpenDive/chatgpt/chatgpt-auth.json` | Schema version 3: active profile, `client_id`, verified subject/email/name, plan type, scopes, retained ID token, access and refresh credentials, expiry, and any pending refresh checkpoint |

The directory is `0700`; `chatgpt-auth.json` is written atomically and kept at `0600`. Tokens never appear in logs, URLs or error messages. Saved ID tokens are retained for profile binding; the current implementation does not send `id_token_hint` to keep saved tokens out of browser URLs.

Stored credentials are owner-only JSON rather than Keychain-encrypted, matching the local login file approach used by Codex on this Mac. Harden this with Keychain-backed encryption before distributing the app more widely.

## Source map

- `macos/Sources/OpenDiveCore/ChatGPT/ChatGPTAuth.swift` — OAuth authorization, PKCE, port fallback, token exchange, refresh, revocation and profile state transitions.
- `ChatGPTLoopbackServer.swift` — loopback HTTP listener, state and onboarding-suffix validation.
- `ChatGPTIDToken.swift` — JWKS parsing, RS256 verification and claim validation.
- `ChatGPTAuthStore.swift` — schema version 3 credential files, owner-only permissions, atomic writes and older-schema handling.
- `ChatGPTHTTPTransport.swift` — HTTP transport and the system-browser opener.
- `ChatGPTAuthModels.swift` — client, endpoints, scopes, ports, session summary and error codes.
- `macos/Sources/OpenDive/ChatGPTAccount.swift` — Settings model and the **ChatGPT account** section.
- `macos/Tests/OpenDiveCoreTests/ChatGPTAuthTests.swift` and `ChatGPTTestSupport.swift` — mock OAuth server, RSA/JWKS signing, loopback callback tests, port fallback, token storage, refresh with and without a returned ID token, account mismatch, invalid grant and sign-out.

## Limits

- OpenDive supports only ChatGPT login. Sessions still route through the Magpie gateway while the ChatGPT session path is being migrated.
- This flow reuses the Codex/ChatGPT OAuth client. Review this choice against OpenAI's terms and branding guidelines before distribution.
- The flow uses fixed loopback ports `1455` and `1457`. If both are occupied, sign-in fails with a port error.
- Settings currently supports one active profile. The file format retains the account binding but there is no account picker or "add another account" control yet.
- A live sign-in and token refresh completed against the production service on December 15, 2026. Live sign-out/revocation was not exercised; unit tests cover those paths. The official button artwork and first-sign-in plan confirmation have not been added yet.
