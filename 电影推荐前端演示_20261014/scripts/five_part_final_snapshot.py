"""Keep the initial rollout backup and capture the final, verified activation."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import viewing_rollout_snapshot as snapshots
snapshots.OUT=Path(__file__).resolve().parents[1]/'outputs/five_part_20261031/activation-final'
if __name__=='__main__':snapshots.main(sys.argv[1])
