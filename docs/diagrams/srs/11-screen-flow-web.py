"""Source of Figures 12 and 13 (screen flow of the website). Run: python3 11-screen-flow-web.py"""
import sys, os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from scr import render, NW
SCREENS = {
 'UI01': 'UI-01 Home and services', 'UI02': 'UI-02 Sign in or register', 'UI03': 'UI-03 Reset password',
 'UI04': 'UI-04 Create order', 'UI05': 'UI-05 Draw canvas', 'UI06': 'UI-06 Order review and submit',
 'UI07': 'UI-07 Privacy policy', 'UI08': 'UI-08 Deposit payment', 'UI09': 'UI-09 Payment result',
 'UI10': 'UI-10 Delivery options', 'UI11': 'UI-11 Final payment', 'UI12': 'UI-12 My account',
 'UI13': 'UI-13 Staff dashboard', 'UI14': 'UI-14 Order review workbench', 'UI15': 'UI-15 Fulfillment workbench', 'UI16': 'UI-16 Refunds',
 'UI17': 'UI-17 Manager dashboard', 'UI18': 'UI-18 Production schedule', 'UI19': 'UI-19 Robots', 'UI20': 'UI-20 Catalog',
 'UI21': 'UI-21 Pricing', 'UI22': 'UI-22 Approvals', 'UI23': 'UI-23 Reports', 'UI28': 'UI-28 Customer reviews',
 'UI24': 'UI-24 Admin dashboard', 'UI25': 'UI-25 Accounts', 'UI26': 'UI-26 Audit log', 'UI27': 'UI-27 System settings',
}
DIALOGS = ['UI02', 'UI07']
GROUPS = {'Customer': ['UI04','UI05','UI06','UI07','UI08','UI09','UI10','UI11','UI12'], 'Staff': ['UI13','UI14','UI15','UI16'],
          'Manager': ['UI17','UI18','UI19','UI20','UI21','UI22','UI23','UI28'], 'Admin': ['UI24','UI25','UI26','UI27']}
EDGES = [
 ('UI01','UI02','sign in [guest]'), ('UI01','UI04','create order'), ('UI02','UI03','forgot password'),
 ('UI04','UI05','draw'), ('UI05','UI04','done'), ('UI04','UI06','continue'), ('UI06','UI07','read policy'), ('UI07','UI06','accept'),
 ('UI06','UI12','submit'), ('UI12','UI06','open quotation'), ('UI06','UI08','approve quotation'),
 ('UI09','UI12','back to orders'), ('UI12','UI10','pay balance'), ('UI10','UI11','continue'),
 ('UI02','UI13','[Staff]'), ('UI02','UI17','[Manager]'), ('UI02','UI24','[Admin]'),
 ('UI13','UI14','open order'), ('UI13','UI15','open fulfillment'), ('UI13','UI16','refunds'),
 ('UI17','UI14','open order [read only]'), ('UI17','UI18','schedule'), ('UI17','UI19','robots'), ('UI17','UI20','catalog'),
 ('UI17','UI21','pricing'), ('UI17','UI22','approvals'), ('UI17','UI23','reports'), ('UI17','UI28','reviews'),
 ('UI24','UI25','accounts'), ('UI24','UI26','audit log'), ('UI24','UI27','settings'),
]
ENTRY = [('e1', 'open application', 'UI01'), ('e2', 'password-reset email', 'UI03'), ('e3', 'gateway redirect', 'UI09')]
PARTS = {'a': {f'UI{n:02d}' for n in range(1, 13)}, 'b': {'UI02'} | {f'UI{n:02d}' for n in range(13, 29)}}
D = 3.1                                            # row spacing, part a
def node(k, x, y): return dict(x=x, y=y, text=SCREENS[k], dialog=k in DIALOGS)
def part_a():
    c0, c1, c2, c3 = -6.0, 0.0, 6.8, 12.6
    N = {'UI01': node('UI01', c1, 0), 'UI02': node('UI02', c3, -D), 'UI03': node('UI03', c3, -2 * D),
         'UI04': node('UI04', c1, -D), 'UI05': node('UI05', c0, -D), 'UI06': node('UI06', c1, -2 * D), 'UI07': node('UI07', c2, -2 * D),
         'UI12': node('UI12', c1, -3 * D), 'UI08': node('UI08', c0, -3 * D), 'UI09': node('UI09', c0, -4 * D),
         'UI10': node('UI10', c2, -4 * D), 'UI11': node('UI11', c2, -5 * D)}
    E = [dict(a='UI01', b='UI02', sa='r', sb='t', label='sign in [guest]', lp=(c1 + 2.0, 0.1, 'left')),
         dict(a='UI01', b='UI04', label='create order'),
         dict(a='UI02', b='UI03', label='forgot password', lp=(c3 - 0.12, -1.5 * D, 'right')),
         dict(a='UI03', b='UI01', sa='r', sb='t', ob=0.9, via=[('x', c3 + 2.6), ('y', 1.0)], label='done', lp=(c3 + 2.7, -1.5 * D, 'left')),
         dict(a='UI04', b='UI05', sa='l', sb='r', oa=0.12, ob=0.12, label='draw', lp=((c0 + c1) / 2, -D + 0.3, 'center')),
         dict(a='UI05', b='UI04', sa='r', sb='l', oa=-0.12, ob=-0.12, label='done', lp=((c0 + c1) / 2, -D - 0.3, 'center')),
         dict(a='UI04', b='UI06', label='continue'),
         dict(a='UI06', b='UI07', sa='r', sb='l', oa=0.12, ob=0.12, label='read policy', lp=((c1 + c2) / 2, -2 * D + 0.3, 'center')),
         dict(a='UI07', b='UI06', sa='l', sb='r', oa=-0.12, ob=-0.12, label='accept', lp=((c1 + c2) / 2, -2 * D - 0.3, 'center')),
         dict(a='UI06', b='UI12', oa=0.7, ob=0.7, label='submit', lp=(c1 + 0.85, -2.5 * D, 'left')),
         dict(a='UI12', b='UI06', sa='t', sb='b', oa=-0.7, ob=-0.7, label='open quotation', lp=(c1 - 0.85, -2.5 * D, 'right')),
         dict(a='UI06', b='UI08', sa='l', sb='t', label='approve quotation', lp=(c0 + 0.15, -2 * D + 0.5, 'left')),
         dict(a='UI08', b='UI09', label='pay at gateway'),
         dict(a='UI09', b='UI12', sa='r', sb='b', ob=-0.9, label='back to orders', lp=(c0 + 2.0, -4 * D + 0.3, 'left')),
         dict(a='UI12', b='UI10', sa='r', sb='t', label='pay balance', lp=(c1 + 1.9, -3 * D + 0.08, 'left')),
         dict(a='UI10', b='UI11', label='continue'),
         dict(a='UI11', b='UI09', sa='l', sb='b', label='pay at gateway', lp=(c0 + 0.15, -5 * D + 0.08, 'left'))]
    ent = [('open application', 'UI01', 't'), ('link in password-reset email', 'UI03', 'b'), ('return from payment gateway', 'UI09', 'l')]
    cl = [(c0 - 2.3, -5 * D - 1.5, c2 + 2.3, -D + 1.9, 'Customer')]
    return N, E, ent, cl
def part_b():
    xA, xB, xC = 0.0, 7.6, 18.0
    S, G = 1.75, 1.0
    row = {}; y = 0.0
    for grp in (['UI15', 'UI16', 'UI14'], ['UI18', 'UI19', 'UI20', 'UI21', 'UI22', 'UI23', 'UI28'], ['UI25', 'UI26', 'UI27']):
        for k in grp: row[k] = y; y -= S
        y -= G
    N = {k: node(k, xC, v) for k, v in row.items()}
    N['UI13'] = node('UI13', xB, row['UI16']); N['UI17'] = node('UI17', xB, row['UI21']); N['UI24'] = node('UI24', xB, row['UI26'])
    N['UI02'] = node('UI02', xA, row['UI21'])
    xtA, xtS, xtM = 3.3, 10.6, 11.4
    def tr(a, b, xt, label, lw=None):
        return dict(a=a, b=b, sa='r', sb='l', via=[('x', xt)], label=label, lp=(xC - NW / 2 - 0.45, row[b] + 0.08, 'right'))
    E = [dict(a='UI02', b='UI13', sa='r', sb='l', via=[('x', xtA)], label='sign in [Staff]', lp=(xB - NW / 2 - 0.45, row['UI16'] + 0.08, 'right')),
         dict(a='UI02', b='UI17', sa='r', sb='l', via=[('x', xtA)], label='sign in [Manager]', lp=(xB - NW / 2 - 0.45, row['UI21'] + 0.08, 'right')),
         dict(a='UI02', b='UI24', sa='r', sb='l', via=[('x', xtA)], label='sign in [Admin]', lp=(xB - NW / 2 - 0.45, row['UI26'] + 0.08, 'right')),
         dict(a='UI13', b='UI14', sa='r', sb='l', ob=0.2, via=[('x', xtS)], label='open order', lp=(xC - NW / 2 - 0.45, row['UI14'] + 0.33, 'right')), tr('UI13', 'UI15', xtS, 'open fulfillment'), tr('UI13', 'UI16', xtS, 'refunds'),
         dict(a='UI17', b='UI14', sa='r', sb='l', ob=-0.2, via=[('x', xtM)], label='open order [read only]', lp=(xtM + 0.15, row['UI14'] - 0.32, 'left')), tr('UI17', 'UI18', xtM, 'schedule'), tr('UI17', 'UI19', xtM, 'robots'),
         tr('UI17', 'UI20', xtM, 'catalog'), tr('UI17', 'UI21', xtM, 'pricing'), tr('UI17', 'UI22', xtM, 'approvals'),
         tr('UI17', 'UI23', xtM, 'reports'), tr('UI17', 'UI28', xtM, 'reviews'),
         tr('UI24', 'UI25', xtS, 'accounts'), tr('UI24', 'UI26', xtS, 'audit log'), tr('UI24', 'UI27', xtS, 'settings')]
    top = lambda ks: max(row[k] for k in ks) + 0.8
    bot = lambda ks: min(row[k] for k in ks) - 0.8
    grp = {'Staff': ['UI15', 'UI16', 'UI14'], 'Manager': ['UI18', 'UI19', 'UI20', 'UI21', 'UI22', 'UI23', 'UI28'], 'Admin': ['UI25', 'UI26', 'UI27']}
    cl = [(xB - 2.2, bot(ks) - 0.1, xC + 2.2, top(ks) + 0.45, g) for g, ks in grp.items()]
    return N, E, [], cl
if __name__ == '__main__':
    N, E, ent, cl = part_a(); render('11a-screen-flow-web.png', N, E, ent, cl, wrap=19)
    N, E, ent, cl = part_b(); render('11b-screen-flow-web.png', N, E, ent, cl, wrap=22)
