"""Back up and compare all existing business and hidden-session rows."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
import subject_rollout_snapshot as snapshots

snapshots.OUT = Path(__file__).resolve().parents[1]/'outputs/dialogue_20261030/activation'
snapshots.TABLES = (*snapshots.TABLES, 'app_hidden_sessions')
if __name__ == '__main__':
    snapshots.main(sys.argv[1])
