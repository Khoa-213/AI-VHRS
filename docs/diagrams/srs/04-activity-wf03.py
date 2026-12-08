"""Source of Figure 4 (WF-03 supervised robot run). Run: python3 04-activity-wf03.py"""
from swim import render
lanes = ['Manager', 'Technical Staff', 'System', 'Fairino FR3']
M, T, Y, R = range(4)
N = {
 's0': ('start', M, 0, 0, ''),
 'm1': ('action', M, 0, 1, 'Schedule job: technician, time'),
 'y1': ('action', Y, 0, 2, 'Package job with hash of approved sketch'),
 't1': ('action', T, 0, 3, 'Download job, check hash'),
 'd1': ('decision', Y, 0, 4.1, 'Hash matches? (BR-22)'),
 'x1': ('end', T, 0, 4.1, 'Not run'),
 'mT': ('merge', T, 0, 5.0, ''),
 't2': ('action', T, 0, 5.9, 'Mount paper and pen, calibrate'),
 't3': ('action', T, 0, 7.0, 'Simulate the path'),
 'd2': ('decision', Y, 0, 8.0, 'Simulation passed? (BR-19)'),
 't4': ('action', T, 0, 9.2, 'Start writing at the workstation'),
 'r1': ('action', R, 0, 10.3, 'Write strokes'),
 'd3': ('decision', Y, 0, 11.4, 'Stop or fault? (BR-20)'),
 't5': ('action', T, 0, 11.4, 'Robot stops; report incident, job FAILED'),
 'e2': ('end', M, 0, 11.4, 'Order PENDING_SCHEDULE'),
 't6': ('action', T, 0, 12.7, 'Photograph sheet: 2 photos or more, QC'),
 'e1': ('end', Y, 0, 13.9, 'PHOTO_UPLOADED'),
}
E = [
 ('s0','m1',''), ('m1','y1',''), ('y1','t1',''), ('t1','d1',''),
 ('d1','x1','[does not match]'), ('d1','mT','[matches]'), ('mT','t2',''), ('t2','t3',''), ('t3','d2',''),
 ('d2','mT','[failed]', [(T,1.05,8.0),(T,1.05,5.0)]),
 ('d2','t4','[passed]'), ('t4','r1',''), ('r1','d3',''),
 ('d3','t5','[stop or fault]'), ('t5','e2',''),
 ('d3','t6','[no stop or fault]'), ('t6','e1',''),
]
if __name__ == '__main__':
    render('04-activity-wf03.png', lanes, N, E, rows=14.0, rowh=0.82)
