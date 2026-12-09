# Herald Health v2.7.4 Backend Patches & Companion Bluetooth Overlay

Drop the files in this folder directly over an extracted `winslow-v2/` (`herald-health-v2.7.3-source-snapshot.zip`) directory:

```sh
cp -R winslow-v2-v2.7.4-patch/* /path/to/winslow-v2/
cd /path/to/winslow-v2
.venv/bin/python upgrade_v274.py
.venv/bin/python -m unittest discover -s tests -v
cd companion && npm test
```

## Backward Compatibility Verified Against Existing v2.7.3 Tests
- **`monitoring_plans.py`**: Preserves `403` when a non-owner clinician submits without `cover_for_owner=True` (keeping `tests/test_monitoring_plans.py` green), while allowing explicit shift coverage (`cover_for_owner=True` or `reassign_owner_to_me=True`) with `author_id` / `author_name` audit columns.
- **`mobile_pairing.py`**: Preserves the exact 5-key default response `{"userId", "origin", "accessToken", "refreshToken", "provider"}` required by `tests/test_mobile_pairing.py`, while issuing a scoped `companionToken` (`MobileDeviceToken`) whenever `include_companion_token=True` is passed.
- **`workspace_auth.py`**: Preserves `validate_id_token()` group/audience/issuer/tenant checks required by `tests/test_bridges.py` while adding 3-tier RBAC (`winslow-coordinators`, `winslow-clinicians`/`winslow-physicians`, `winslow-admins`) and `ClinicianSession` silent refresh support.
