---
name: upstream
description: Expert agent for updates, the login and releases of the Ecovacs (Open) integration. Use when a new Home Assistant or deebot-client version is out, when merging the upstream branch, when the login fails (errors 0003, 1013), when working on login2.py, config_flow.py or controller.py, or when publishing a version.
---

# Updates, login and releases

This repo replaces the official `ecovacs` integration of Home Assistant, with the same domain. Read [HANDOFF.md](../HANDOFF.md) first for the current state.

---

## Branches

| Branch | Content |
|--------|---------|
| `upstream` | Unmodified copies of the official integration, one commit per imported version. Never change anything there |
| `main` | `upstream` plus our changes. HACS installs from it |

## Importing a new Home Assistant version

1. Take the integration from the **released package**, not from the core repository: only the package has the built `translations/`.
   ```bash
   pip download --no-deps homeassistant==<version> -d /tmp/ha && unzip -q /tmp/ha/*.whl 'homeassistant/components/ecovacs/*' -d /tmp/ha
   git switch upstream
   rm -r custom_components/ecovacs && cp -r /tmp/ha/homeassistant/components/ecovacs custom_components/
   git add -A && git commit -m "Import official ecovacs integration from Home Assistant <version>"
   git switch main && git merge upstream
   ```
2. Conflicts: `strings.json` stays deleted; in `manifest.json` keep our `codeowners`, `documentation`, `issue_tracker` and `version`, take the new requirements.
3. Update the versions in `requirements_test.txt`, `hacs.json`, `README.md` and `NOTICE`.
4. Check what we use of `deebot-client` that is private: `Device._handle_message` (`extras.py`), `Authenticator._auth_client` (`config_flow.py`, `controller.py`) and what `login2.py` patches.
5. Drop what became official. Compare the behaviour first, and keep every `unique_id`.
6. Run the tests. Never publish an untested merge.

## Login

- Since November 2026 the old login fails with `1013`, and no verification code is sent (`0003`). Upstream: [core#194725](https://github.com/home-assistant/core/issues/194725), core pull request #199055 and client.py pull request #1920.
- `login2.py` patches the login client: `v2/user/login2` -> `HIGH_RISK` with a ticket -> `sendEmailVerifyCode` with `EMAIL_LOGIN_RISK_CHECK` -> `v2/user/loginByRiskVerify`. `install_login2` is called in `config_flow.py` and `controller.py`, only for the cloud (not for self-hosted servers).
- `login2.py` signs with `_CLIENT_KEY` and `_CLIENT_SECRET` of `deebot_client.authentication`; it holds no copy. They belong to the Ecovacs app, are the same for everybody and are public. They are no leak.
- Remove `login2.py` when the fix is in the pinned `deebot-client` **and** a login from scratch was tested by the owner. The file is the reason for the GPL-3.0 licence together with `deebot-client`.
- Never type, ask for or log a password or a verification code, and do not simulate a login against the real servers.

## Publishing

1. `ruff check . && ruff format --check . && python -m pytest`
2. Raise `version` in `manifest.json`: `<Home Assistant version>.<counter>`
3. One commit per change, message in English: what and why
4. Push `main`. There are no tags or releases yet: HACS follows the branch
5. The owner updates in HACS and restarts

## Rules

- Commits only in the name of `VoidElle` (`26171008+VoidElle@users.noreply.github.com`): no co-author lines and no tool names in commits or issues.
- Every file or idea taken over gets its credit in `NOTICE`.
- The repo is public: no email, PIN, address, serial number, map ID, room or person of the owner in code, tests, documents or commits.
