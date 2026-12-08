"""Source of Figure 14 (screen flow of the desktop app). Run: python3 12-screen-flow-desktop.py"""
import sys, os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from scr import render, NW
S = {'UI29': 'UI-29 Technician sign-in', 'UI30': 'UI-30 Overview', 'UI31': 'UI-31 Job list', 'UI32': 'UI-32 Job detail and download',
     'UI33': 'UI-33 Run, monitor and stop', 'UI34': 'UI-34 Photos and QC', 'UI35': 'UI-35 Robot station', 'UI36': 'UI-36 Robot history', 'UI37': 'UI-37 Settings'}
E = [('UI29','UI30','signed in [Technical Staff]'), ('UI30','UI31','jobs'), ('UI31','UI32','open job'), ('UI32','UI33','prepare and run'),
     ('UI33','UI32','finished or stopped'), ('UI32','UI34','add photos [job WRITTEN]'), ('UI30','UI35','robot'), ('UI30','UI36','history'),
     ('UI30','UI37','settings'), ('UI34','UI31','done')]
X0, X2, X3 = 0.0, 8.0, 17.0
D = 3.0
pos = {'UI29': (X0, 0), 'UI30': (X0, -D), 'UI35': (X2, 0), 'UI36': (X2, -D), 'UI37': (X2, -2 * D),
       'UI31': (X0, -3 * D), 'UI32': (X2, -3 * D), 'UI33': (X3, -3 * D), 'UI34': (X2, -4 * D)}
N = {k: dict(x=x, y=y, text=S[k]) for k, (x, y) in pos.items()}
EE = [dict(a='UI29', b='UI30', label='signed in [Technical Staff]'),
      dict(a='UI30', b='UI31', label='jobs'),
      dict(a='UI30', b='UI35', sa='r', sb='l', via=[('x', 4.0)], label='robot', lp=(X2 - NW / 2 - 0.45, 0.1, 'right')),
      dict(a='UI30', b='UI36', sa='r', sb='l', via=[('x', 4.0)], label='history', lp=(X2 - NW / 2 - 0.45, -D + 0.1, 'right')),
      dict(a='UI30', b='UI37', sa='r', sb='l', via=[('x', 4.0)], label='settings', lp=(X2 - NW / 2 - 0.45, -2 * D + 0.1, 'right')),
      dict(a='UI31', b='UI32', sa='r', sb='l', label='open job', lp=((X0 + X2) / 2, -3 * D + 0.1, 'center')),
      dict(a='UI32', b='UI33', sa='r', sb='l', oa=0.15, ob=0.15, label='prepare and run', lp=((X2 + X3) / 2, -3 * D + 0.35, 'center')),
      dict(a='UI33', b='UI32', sa='l', sb='r', oa=-0.15, ob=-0.15, label='finished or stopped', lp=((X2 + X3) / 2, -3 * D - 0.4, 'center')),
      dict(a='UI32', b='UI34', label='add photos [job WRITTEN]'),
      dict(a='UI34', b='UI31', sa='l', sb='b', label='done', lp=((X0 + X2) / 2, -4 * D + 0.1, 'center'))]
if __name__ == '__main__':
    render('12-screen-flow-desktop.png', N, EE, [('open desktop app', 'UI29', 't')], [], wrap=22)
