import sys, os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
"""Source of Figure 11 (state machine of Order.production_status). Run: python3 10-state-production.py"""
from stm import render
T = [  # from, to, event [guard] / actor  (used for the transition table and the PlantUML mirror)
 ('NOT_STARTED','PENDING_SCHEDULE','deposit paid [BR-10 BR-17] / System'),
 ('PENDING_SCHEDULE','SCHEDULED','schedule job [BR-18] / Manager'),
 ('SCHEDULED','PENDING_SCHEDULE','unschedule, robot unavailable [BR-18] / Manager'),
 ('SCHEDULED','PREPARING','prepare robot [BR-19] / Technical Staff'),
 ('PREPARING','WRITING','start run [BR-19] / Technical Staff'),
 ('PREPARING','FAILED','incident / Technical Staff'),
 ('WRITING','PAUSED','pause / Technical Staff'),
 ('PAUSED','WRITING','resume / Technical Staff'),
 ('WRITING','WRITTEN','run finished DONE / Robot Agent'),
 ('WRITING','FAILED','fault or E-Stop [BR-20] / Technical Staff'),
 ('PAUSED','FAILED','incident / Technical Staff'),
 ('FAILED','PENDING_SCHEDULE','reschedule / Manager'),
 ('WRITTEN','PHOTO_UPLOADED','2 photos or more, QC passed [BR-21] / Technical Staff'),
 ('WRITTEN','REWRITE_REQUIRED','needs rewrite / Staff'),
 ('PHOTO_UPLOADED','FINISHED','product accepted [BR-13] / Customer'),
 ('PHOTO_UPLOADED','REWRITE_REQUIRED','rewrite [BR-13, once] / Customer'),
 ('REWRITE_REQUIRED','PENDING_SCHEDULE','reschedule [BR-18] / Manager'),
]
X0, X1, X2 = -7.6, 0.0, 7.6           # columns
R = lambda r: -1.45 * r              # rows
nodes = {'NOT_STARTED': (X1, R(0)), 'PENDING_SCHEDULE': (X1, R(1)), 'SCHEDULED': (X1, R(2)), 'PREPARING': (X1, R(3)), 'WRITING': (X1, R(4)),
         'PAUSED': (X2, R(4)), 'FAILED': (X2, R(5.6)), 'WRITTEN': (X1, R(6.9)), 'PHOTO_UPLOADED': (X1, R(8.4)), 'REWRITE_REQUIRED': (X0, R(8.4)), 'FINISHED': (X1, R(9.9))}
E = [
 dict(a='NOT_STARTED', b='PENDING_SCHEDULE', label='deposit paid [BR-10, BR-17]'),
 dict(a='PENDING_SCHEDULE', b='SCHEDULED', oa=-0.5, ob=-0.5, label='schedule job\n[robot available (BR-18)]', lp=(X1 - 0.6, R(1.5), 'right')),
 dict(a='SCHEDULED', b='PENDING_SCHEDULE', sa='t', sb='b', oa=0.5, ob=0.5, label='unschedule [BR-18]', lp=(X1 + 0.6, R(1.5), 'left')),
 dict(a='SCHEDULED', b='PREPARING', label='prepare robot [BR-19]'),
 dict(a='PREPARING', b='WRITING', label='start run [calibrated, simulation\npassed (BR-19)]', lp=(X1 - 0.1, R(3.5), 'right')),
 dict(a='WRITING', b='PAUSED', sa='r', sb='l', oa=0.12, ob=0.12, label='pause', lp=((X1 + X2) / 2, R(4) + 0.28, 'center')),
 dict(a='PAUSED', b='WRITING', sa='l', sb='r', oa=-0.12, ob=-0.12, label='resume', lp=((X1 + X2) / 2, R(4) - 0.3, 'center')),
 dict(a='WRITING', b='WRITTEN', label='run finished', lp=(X1 + 0.1, R(4.9), 'left')),
 dict(a='WRITING', b='FAILED', sa='b', sb='l', oa=0.7, via=[('y', R(5.6))], label='fault or E-Stop [BR-20]', lp=(X1 + 0.85, R(5.6) + 0.2, 'left')),
 dict(a='PREPARING', b='FAILED', sa='r', sb='r', oa=0.0, ob=-0.17, via=[('x', X2 + 2.1)], label='incident', lp=(X2 + 2.15, R(3.6), 'left')),
 dict(a='PAUSED', b='FAILED', label='incident', oa=0.4, ob=0.4, lp=(X2 + 0.5, R(4.9), 'left')),
 dict(a='FAILED', b='PENDING_SCHEDULE', sa='r', sb='r', oa=0.17, ob=0.0, via=[('x', X2 + 2.9)], label='reschedule', lp=(X2 + 2.95, R(3.0), 'left')),
 dict(a='WRITTEN', b='PHOTO_UPLOADED', label='photos uploaded [2 photos,\nQC passed (BR-21)]', lp=(X1 + 0.1, R(7.7), 'left')),
 dict(a='WRITTEN', b='REWRITE_REQUIRED', sa='l', sb='t', label='needs rewrite', lp=(X0 + 0.15, R(6.9) + 0.28, 'left')),
 dict(a='PHOTO_UPLOADED', b='FINISHED', label='product accepted [BR-13]', lp=(X1 + 0.1, R(9.15), 'left')),
 dict(a='PHOTO_UPLOADED', b='REWRITE_REQUIRED', sa='l', sb='r', label='rewrite [free rewrite left (BR-13)]', lp=((X0 + X1) / 2 + 0.6, R(8.4) + 0.28, 'center')),
 dict(a='REWRITE_REQUIRED', b='PENDING_SCHEDULE', sa='l', sb='l', via=[('x', X0 - 2.2)], label='reschedule [BR-18]', lp=(X0 - 2.15, R(4.2), 'left')),
]
if __name__ == '__main__':
    render('10-state-production.png', nodes, E, finals=('FINISHED',), start=('NOT_STARTED', 't'), fs=6.0, bw=3.9)
