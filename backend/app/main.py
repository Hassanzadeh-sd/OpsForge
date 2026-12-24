"""OpsForge Backend compatibility entrypoint.

production startup keeps using  ``backend.app.main:app``, the actual application assembly lives in 
``backend.app.application``. This keeps the deployment contract unchanged while preventing the entrypoint from growing again.
"""

from __future__ import annotations

import sys

from backend.app import application as _application


# point the compatibility module directly at the real application module. Monkeypatches on private functions from historical tests or extension code 
# monkeypatch still affects the same module object, so there is no 'duplicated global state' during the migration.
sys.modules[__name__] = _application
