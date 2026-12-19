"""Process one PDF synchronization request outside the UI process."""

import json
from pathlib import Path
import sys

from reference_hub.database import LibraryDatabase
from reference_hub.services.native_pdf_sync import SignedPdfError, SyncConflict, sync_reference


def main() -> int:
    try:
        request = json.loads(sys.stdin.readline())
        result = sync_reference(LibraryDatabase(Path(request["database"])), int(request["reference"]),
                                request.get("password"), request.get("resolution"), request.get("signed_approval"))
        response = {"ok": True, **result}
    except Exception as error:
        response = {"ok": False, "conflict": isinstance(error, SyncConflict), "message": str(error)}
        if isinstance(error, SignedPdfError):
            response["signed_hash"] = error.source_hash
    print(json.dumps(response, ensure_ascii=True), flush=True)
    return 0 if response["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
