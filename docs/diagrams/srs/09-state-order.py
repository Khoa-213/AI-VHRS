import sys, os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
"""Source of Figure 10 (state machine of Order.order_status). Run: python3 09-state-order.py"""
from stm import render
T = [  # from, to, label (event [guard] / actor)
 ('DRAFT','SUBMITTED','submit [BR-03 BR-04 BR-07] / Customer'),
 ('SUBMITTED','ACCEPTED','accept / Staff'),
 ('SUBMITTED','REJECTED','reject [BR-04 BR-23] / Staff'),
 ('SUBMITTED','NEED_INFO','ask info / Staff'),
 ('NEED_INFO','SUBMITTED','provide info / Customer'),
 ('ACCEPTED','AWAITING_PRIVACY','send quotation [BR-25 not met] / Staff'),
 ('ACCEPTED','QUOTED','send quotation [BR-22 BR-25] / Staff'),
 ('AWAITING_PRIVACY','QUOTED','accept policy [BR-25] / Customer'),
 ('QUOTED','AWAITING_DEPOSIT','approve quote [BR-08] / Customer'),
 ('QUOTED','ACCEPTED','request change / Customer'),
 ('AWAITING_DEPOSIT','CONFIRMED','deposit paid [BR-10] / Gateway'),
 ('CONFIRMED','AWAITING_ACCEPTANCE','photos QC passed [BR-17 BR-21] / Technical Staff'),
 ('AWAITING_ACCEPTANCE','AWAITING_FINAL_PAYMENT','accept, or 7 days [BR-13] / Customer, Scheduler'),
 ('AWAITING_ACCEPTANCE','CONFIRMED','rewrite [BR-13, once] / Customer'),
 ('AWAITING_FINAL_PAYMENT','READY_TO_DELIVER','balance paid [BR-11] / Gateway'),
 ('READY_TO_DELIVER','DELIVERING','shipment created [BR-12 BR-17] / Staff'),
 ('READY_TO_DELIVER','COMPLETED','handed over [BR-17] / Staff'),
 ('DELIVERING','COMPLETED','delivered / Carrier'),
 ('DELIVERING','READY_TO_DELIVER','delivery failed / Staff'),
]
X0, X1, X2 = -10.2, 0.0, 9.6
XF = X0 - 2.4
R = lambda r: -1.8 * r
nodes = {'DRAFT': (X1, R(-0.6)), 'SUBMITTED': (X1, R(1.1)), 'REJECTED': (X0, R(1.1)), 'NEED_INFO': (X2, R(1.1)), 'ACCEPTED': (X1, R(2.4)),
         'AWAITING_PRIVACY': (X2, R(3.0)), 'QUOTED': (X1, R(3.7)), 'AWAITING_DEPOSIT': (X1, R(4.8)), 'CONFIRMED': (X1, R(6.3)), 'CANCELLED': (X0, R(6.3)),
         'AWAITING_ACCEPTANCE': (X1, R(7.8)), 'AWAITING_FINAL_PAYMENT': (X1, R(9.6)), 'READY_TO_DELIVER': (X1, R(10.8)),
         'DELIVERING': (X1, R(12.2)), 'COMPLETED': (X1, R(13.6)), '__END__': (XF, R(1.1))}
boxes = []
E = [
 dict(a='DRAFT', b='SUBMITTED', label='submit\n[complete (BR-07)]', lp=(X1 + 0.15, R(0.25), 'left')),
 dict(a='SUBMITTED', b='ACCEPTED', label='accept'),
 dict(a='SUBMITTED', b='REJECTED', sa='l', sb='r', label='reject [not acceptable\n(BR-04, BR-23)]', lp=((X0 + X1) / 2 + 0.2, R(1.1) + 0.08, 'center')),
 dict(a='SUBMITTED', b='NEED_INFO', sa='r', sb='l', oa=0.12, ob=0.12, label='ask for information', lp=((X1 + X2) / 2, R(1.1) + 0.3, 'center')),
 dict(a='NEED_INFO', b='SUBMITTED', sa='l', sb='r', oa=-0.12, ob=-0.12, label='provide information', lp=((X1 + X2) / 2, R(1.1) - 0.3, 'center')),
 dict(a='ACCEPTED', b='QUOTED', oa=0.7, ob=0.7, label='send quotation\n[policy accepted\n(BR-22, BR-25)]', lp=(X1 + 0.8, R(3.05), 'left')),
 dict(a='QUOTED', b='ACCEPTED', sa='t', sb='b', oa=-0.7, ob=-0.7, label='request change', lp=(X1 - 0.8, R(3.05), 'right')),
 dict(a='ACCEPTED', b='AWAITING_PRIVACY', sa='r', sb='t', label='send quotation [policy not accepted (BR-25)]', lp=(X1 + 2.7, R(2.4) + 0.3, 'left')),
 dict(a='AWAITING_PRIVACY', b='QUOTED', sa='b', sb='r', label='accept policy', lp=(X2 + 0.1, R(3.4), 'left')),
 dict(a='QUOTED', b='AWAITING_DEPOSIT', label='approve quotation [within 7 days (BR-08)]'),
 dict(a='AWAITING_DEPOSIT', b='CONFIRMED', label='deposit paid [within 3 days (BR-10)]'),
 dict(a='CONFIRMED', b='AWAITING_ACCEPTANCE', oa=-0.7, ob=-0.7, label='photos uploaded [2 photos,\nQC passed (BR-17, BR-21)]', lp=(X1 - 0.8, R(7.05), 'right')),
 dict(a='AWAITING_ACCEPTANCE', b='CONFIRMED', sa='t', sb='b', oa=0.7, ob=0.7, label='ask for rewrite\n[first rewrite (BR-13)]', lp=(X1 + 0.8, R(7.05), 'left')),
 dict(a='AWAITING_ACCEPTANCE', b='AWAITING_FINAL_PAYMENT', label='accept, or time out [7 days (BR-13)]'),
 dict(a='AWAITING_FINAL_PAYMENT', b='READY_TO_DELIVER', label='balance paid [BR-11]'),
 dict(a='READY_TO_DELIVER', b='DELIVERING', oa=-0.7, ob=-0.7, label='create shipment\n[fully paid (BR-12, BR-17)]', lp=(X1 - 0.8, R(11.5), 'right')),
 dict(a='DELIVERING', b='READY_TO_DELIVER', sa='t', sb='b', oa=0.7, ob=0.7, label='delivery failed', lp=(X1 + 0.8, R(11.5), 'left')),
 dict(a='DELIVERING', b='COMPLETED', label='delivered'),
 dict(a='READY_TO_DELIVER', b='COMPLETED', sa='r', sb='r', via=[('x', X1 + 3.6)], label='hand over [pickup, fully paid (BR-17)]', lp=(X1 + 3.8, R(12.9), 'left')),
 dict(a='CONFIRMED', b='CANCELLED', sa='l', sb='r', label='cancel [writing not\nstarted (BR-14, BR-16)]', lp=(X1 - 2.3, R(6.3) + 0.3, 'right')),
 dict(a='AWAITING_DEPOSIT', b='CANCELLED', sa='l', via=[('x', X0)], sb='t', label='time out [deposit not\npaid in 3 days (BR-10)]', lp=(X0 + 0.15, R(5.45), 'left')),
 dict(a='READY_TO_DELIVER', b='CANCELLED', sa='l', via=[('x', X0)], sb='b', label='close order', lp=(X0 + 0.15, R(9.6), 'left')),
]
E += [dict(a='REJECTED', b='__END__', sa='l', sb='r'),
      dict(a='CANCELLED', b='__END__', sa='l', sb='b', via=[('x', XF)]),
      dict(a='COMPLETED', b='__END__', sa='l', sb='b', via=[('x', XF)])]
if __name__ == '__main__':
    render('09-state-order.png', nodes, E, start=('DRAFT', 't'), boxes=boxes, fs=5.8, bw=5.2)
