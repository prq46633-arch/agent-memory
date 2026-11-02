"""Reuse consistent backup and business-row checks for the visibility rollout."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
import subject_rollout_snapshot as snapshots

snapshots.OUT = Path(__file__).resolve().parents[1] / 'outputs/session_visibility_20261030'
if __name__ == '__main__':
    snapshots.main(sys.argv[1])
