"""Source of Figure 2 (WF-01 Copy-Restore: from the photo to the approved sketch). Run: python3 02-activity-wf01.py"""
from swim import render
lanes = ['Customer', 'System', 'Staff']
C, Y, S = range(3)
N = {
 's0': ('start', C, 0, 0, ''),
 'mA': ('merge', C, 0, 0.6, ''),
 'a1': ('action', C, 0, 1, 'Upload photo of the original, choose paper, pen, ink'),
 'd1': ('decision', Y, 0, 2, 'Photo usable? (BR-04)'),
 'a2': ('action', C, 0, 3, 'Submit order'),
 'y1': ('action', Y, 0, 4, 'Estimate price, set SUBMITTED'),
 'd2': ('decision', S, 0, 5, 'Order acceptable? (BR-04, BR-23)'),
 'er': ('end', Y, 0, 5, 'Rejected or info needed'),
 's1': ('action', S, 0, 6, 'Run AI stroke recovery'),
 'd3': ('decision', Y, 0, 7, 'Strokes recovered? (BR-22)'),
 's3': ('action', S, 0, 7, 'Draw strokes by hand'),
 'mS': ('merge', S, 0, 8, ''),
 's2': ('action', S, 0, 8.9, 'Check strokes, save sketch version'),
 'y2': ('action', Y, 0, 10, 'Store sketch, hash of approved version'),
 'e1': ('end', S, 0, 11.1, 'Ready for quotation'),
}
E = [
 ('s0','mA',''), ('mA','a1',''), ('a1','d1',''),
 ('d1','mA','[not usable]', [(C,1.05,2),(C,1.05,0.6)]),
 ('d1','a2','[usable]'),
 ('a2','y1',''), ('y1','d2',''),
 ('d2','er','[rejected or needs info]'),
 ('d2','s1','[accepted]'), ('s1','d3',''),
 ('d3','mS','[recovered]'), ('d3','s3','[not recovered]'),
 ('s3','mS',''), ('mS','s2',''), ('s2','y2',''), ('y2','e1',''),
]
if __name__ == '__main__':
    render('02-activity-wf01.png', lanes, N, E, rows=11.2, rowh=0.86)
