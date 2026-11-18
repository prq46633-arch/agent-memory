"""Resume local Mock data with the same personal-viewing application extension."""
import argparse
from pathlib import Path
import sys

PROJECT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--backend-root',type=Path,required=True)
    parser.add_argument('--work-dir',type=Path,required=True)
    parser.add_argument('--port',type=int,default=8000)
    args=parser.parse_args()
    backend,work=args.backend_root.resolve(strict=True),args.work_dir.resolve(strict=True)
    memory,movies=work/'memory.sqlite3',work/'movies.sqlite3'
    if not memory.is_file() or not movies.is_file() or not 1<=args.port<=65535:
        raise ValueError('existing_mock_databases_and_valid_port_required')
    if memory.is_symlink() or movies.is_symlink():raise ValueError('linked_database_rejected')
    sys.path[:0]=[str(PROJECT/'scripts'),str(backend/'src'),str(backend)]
    from backend4_policy import create_app
    from strategy_recommendation.api.config import AppConfig
    from strategy_recommendation.api.mock_dependencies import MOCK_DEPENDENCIES
    from strategy_recommendation.request_coordinator import ExecutionConfig
    import uvicorn
    app=create_app(AppConfig(memory,movies,ExecutionConfig(10,31,3,10,MOCK_DEPENDENCIES.profile),
                              cors_origins=('http://127.0.0.1:8765',)),dependencies=MOCK_DEPENDENCIES)
    uvicorn.run(app,host='127.0.0.1',port=args.port,workers=1,access_log=False)


if __name__=='__main__':main()
