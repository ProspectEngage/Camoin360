"""Explicit additive migration / read-only verification for report ownership."""
import argparse
from pathlib import Path
import os
from dotenv import load_dotenv
load_dotenv(Path(__file__).resolve().parents[2]/'.env')
load_dotenv(Path(__file__).resolve().parents[3]/'.env')


def verify(connection):
    connection.execute('SELECT report_key, organization_id, module, report_type, parameters, data_scope, execution_id, status, trigger, started_at, deadline_at, lease_expires_at, completed_at, last_success_at, payload, error_code, requests_used, request_limit FROM report_refresh_state LIMIT 0')


def main(argv=None):
    from .. import database
    from ..report_refresh_schema import initialize_report_refresh_schema
    parser=argparse.ArgumentParser(description='Check or explicitly apply additive report refresh schema. No providers or seeds.')
    parser.add_argument('--apply',action='store_true')
    parser.add_argument('--expected-database')
    parser.add_argument('--expected-schema')
    args=parser.parse_args(argv)
    if args.apply and (not args.expected_database or not args.expected_schema):
        parser.error('--apply requires --expected-database and --expected-schema')
    try:
        with database._connect(connect_timeout=2,options='-c statement_timeout=5000 -c lock_timeout=1000') as connection:
            schema=connection.execute('SELECT current_schema() AS schema').fetchone()['schema']
            if args.apply and (connection.info.dbname!=args.expected_database or schema!=args.expected_schema):
                raise RuntimeError('Migration target mismatch')
            if args.apply: initialize_report_refresh_schema(connection)
            verify(connection)
    except Exception:
        print('Report refresh schema unavailable or migration target rejected.')
        return 2
    print('Report refresh schema ready.')
    return 0


if __name__=='__main__':
    raise SystemExit(main())
