"""Keep the initial rollout backup and capture the recommendation feedback activation."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import viewing_rollout_snapshot as snapshots
snapshots.OUT=Path(__file__).resolve().parents[1]/'outputs/recommendation_feedback_20261031/activation'
if __name__=='__main__':snapshots.main(sys.argv[1])
