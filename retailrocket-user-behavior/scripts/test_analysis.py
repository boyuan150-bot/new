"""Small adversarial tests of ordering, exposure windows and censoring."""
import unittest
import pandas as pd
from analyze import DAY, ordered_item_funnel, retention_table, segment_name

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

if __name__=='__main__':
    unittest.main()
