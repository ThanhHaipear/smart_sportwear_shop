"""Promote an explicitly reviewed local learning proposal. No network access."""
import argparse
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.services.context_dictionary import DEFAULT,promote

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate',type=Path,required=True)
    parser.add_argument('--dictionary',type=Path,default=DEFAULT)
    parser.add_argument('--review',required=True,help='Reference to positive/negative regression evidence')
    parser.add_argument('--approve-reviewed',action='store_true')
    args=parser.parse_args()
    if not args.approve_reviewed:parser.error('Requires explicit --approve-reviewed after checking meaning/context and regression cases')
    promote(args.candidate,args.dictionary,args.review)
    print('Reviewed phrase promoted; exact original backup retained. Proposal remains available.')
