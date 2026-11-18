"""Report startup exception locations without credentials or exception text."""
from pathlib import Path
import sys
import traceback
sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_backend4_real import main
try:
    raise SystemExit(main())
except Exception as error:
    print('startup_error_type:', type(error).__name__, flush=True)
    for frame in traceback.extract_tb(error.__traceback__):
        print(frame.filename, frame.lineno, frame.name, flush=True)
    raise SystemExit(1)
