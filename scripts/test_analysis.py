"""Small adversarial tests of ordering, exposure windows and censoring."""
import unittest
import numpy as np
import pandas as pd
from analyze import (DAY, ordered_item_funnel, retention_table, segment_name,
                     _cart_prep, _strata_agg, _standardized_estimate,
                     _bootstrap_standardized, covariate_balance)

class AnalysisTests(unittest.TestCase):
    def test_item_order_ties_and_window(self):
        # One valid pair. Other rows test cross-item mixing, equal timestamps,
        # reversed order, events outside 7d, and incomplete observation.
        rows=[(1,1,1,'view'),(1,1,2,'addtocart'),(1,1,3,'transaction'),
              (2,1,1,'view'),(2,2,2,'addtocart'),(2,2,3,'transaction'),
              (3,1,1,'view'),(3,1,1,'addtocart'),(3,1,2,'transaction'),
              (4,1,2,'view'),(4,1,1,'addtocart'),(4,1,3,'transaction'),
              (5,1,1,'view'),(5,1,8*DAY,'addtocart'),
              (6,1,29*DAY,'view'),(6,1,29*DAY+1,'addtocart')]
        e=pd.DataFrame(rows,columns=['visitorid','itemid','timestamp','event'])
        r=ordered_item_funnel(e,30)
        self.assertEqual(r.pairs.tolist(),[5,1,1])

    def test_retention_eligibility(self):
        users=pd.DataFrame({'visitorid':[1,2,3],'first_day':[0,5,9]})
        ud=pd.DataFrame({'visitorid':[1,1,2,2,3],'day':[0,7,5,6,9]})
        r,_=retention_table(ud,users,10,horizons=[1,7])
        self.assertEqual(r.eligible_visitors.tolist(),[3,1])
        self.assertEqual(r.returned_visitors.tolist(),[1,1])

    def test_segment_exclusivity_and_precedence(self):
        f=pd.DataFrame({'purchases_7':[1,0,0,0], 'carts_7':[1,1,0,0],
                        'active_days_7':[2,2,2,1],'views_7':[5,5,5,1]})
        self.assertEqual(list(segment_name(f)),['purchased','cart_no_purchase','engaged_browse','light_browse'])

    def test_cart_comparison_helpers(self):
        rng=np.random.default_rng(0);n=20000
        f=pd.DataFrame({'visitorid':np.arange(n),'purchases_7':np.zeros(n,dtype=int),
                        'carts_7':rng.integers(0,2,n),'active_days_7':rng.integers(1,8,n),
                        'views_7':rng.integers(0,15,n),'events_7':rng.integers(1,20,n),
                        'return_30':rng.integers(0,2,n),'purchase_next30':rng.integers(0,2,n),
                        'first_day':rng.integers(0,60,n)})
        f['era']=np.where(f.first_day<=30,'early','late')
        g=_cart_prep(f)
        gg=g[['era','active_bin','view_bin','cart_user','return_30','purchase_next30']]
        a=_standardized_estimate(_strata_agg(gg));b=_standardized_estimate(_strata_agg(gg))
        pd.testing.assert_frame_equal(a,b)
        self.assertEqual(set(a.outcome),{'return30','purchase30'})
        bal=covariate_balance(f)
        self.assertEqual(set(bal.covariate),{'active_days_7','views_7','events_7'})
        self.assertEqual(len(bal),6)
        b1=_bootstrap_standardized(gg,5,seed=1);b2=_bootstrap_standardized(gg,5,seed=1)
        pd.testing.assert_frame_equal(b1,b2)
        self.assertEqual(list(b1.columns),['era','outcome','standardized_gap','standardized_rr'])
        self.assertEqual(len(b1),5*4)

if __name__=='__main__':
    unittest.main()
