"""Source of Figure 3 (WF-02 Template writing: from the text to the approved sketch). Run: python3 03-activity-wf02.py"""
from swim import render
lanes = ['Customer', 'System', 'Staff']
C, Y, S = range(3)
N = {
 's0': ('start', C, 0, 0, ''),
 'mA': ('merge', C, 0, 0.6, ''),
 'a1': ('action', C, 0, 1, 'Choose template, type the text, choose paper, pen, ink'),
 'd1': ('decision', Y, 0, 2, 'Text supported and fits paper? (BR-07)'),
 'y1': ('action', Y, 0, 3.2, 'Generate strokes from template and show preview'),
 'a2': ('action', C, 0, 4.3, 'Check preview, submit order'),
 'y2': ('action', Y, 0, 5.4, 'Estimate price, set SUBMITTED'),
 'd2': ('decision', S, 0, 6.4, 'Order acceptable? (BR-04, BR-23)'),
 'er': ('end', Y, 0, 6.4, 'Rejected or info needed'),
 's1': ('action', S, 0, 7.6, 'Check strokes, set complexity, save sketch'),
 'e1': ('end', S, 0, 8.8, 'Ready for quotation'),
}
E = [
 ('s0','mA',''), ('mA','a1',''), ('a1','d1',''),
 ('d1','mA','[not supported]', [(C,1.05,2),(C,1.05,0.6)]),
 ('d1','y1','[supported and fits]'), ('y1','a2',''), ('a2','y2',''), ('y2','d2',''),
 ('d2','er','[rejected or needs info]'), ('d2','s1','[accepted]'), ('s1','e1',''),
]
if __name__ == '__main__':
    render('03-activity-wf02.png', lanes, N, E, rows=9.5, rowh=0.86)
