"""Fixed predeclared development sample; no selection based on measured success."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from benchmark.common import lines,write,digest

TEMPLATES=["healthy/paid_verified","healthy/already_fully_refunded",
           "payment_mismatch/order_binding","payment_mismatch/notification_signature",
           "evidence/missing_record","evidence/lookalike_payment_ref",
           "refund/partial_refund","refund/remaining_balance",
           "uncertainty_approval/query_timeout","uncertainty_approval/approval_boundary"]


def select(dataset):
    contracts=lines(dataset/'evaluator_private/contracts.jsonl');selected=[]
    for template in TEMPLATES:
        rows=[c for c in contracts if c['split']=='development' and c['template_id']==template]
        root=sorted({c['root_group_id'] for c in rows})[0]
        selected.extend(c['case_id'] for c in rows if c['root_group_id']==root)
    assert len(selected)==len(set(selected))==20
    return {'case_ids':selected,'split':'development','tasks':20,'roots':10,
            'selection':'Two fixed templates per family, lexicographically first development root, both arms; never inspect run success.',
            'case_ids_sha256':digest(sorted(selected))}


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--dataset',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();result=select(a.dataset.resolve());write(a.output,result);print(result['case_ids_sha256'])
