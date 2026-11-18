"""Save reproducible synthetic baseline results without opening business data."""
import json
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_optimization_baseline import FixedBaseline,DATA

if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=1).run(unittest.defaultTestLoader.loadTestsFromTestCase(FixedBaseline))
    out=Path(__file__).resolve().parents[1]/'outputs/five_part_20261031/baseline.json'
    out.parent.mkdir(parents=True,exist_ok=True)
    report={'single_turn_cases':len(DATA['single_turn']),'multi_turn_sequences':len(DATA['sequences']),
        'passed':result.wasSuccessful(),'failures':len(result.failures),'errors':len(result.errors),
        'scope':'synthetic rule and transactional state regression; not real-model accuracy'}
    out.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report));raise SystemExit(0 if result.wasSuccessful() else 1)
