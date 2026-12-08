"""Source of Figure 8 (use cases of the Technical Staff in the desktop app). Run: python3 08-usecase-production.py"""
from ucd import figure
actors = {'Technical Staff': ('L', 3.5, ''), 'Fairino FR3 robot': ('R', 3.0, 'external system')}
ucs = {
 'UC-31': (0, 0, 'View assigned jobs'), 'UC-32': (0, 1, 'Download job'), 'UC-33': (0, 2, 'Prepare and calibrate robot'),
 'UC-34': (0, 3, 'Simulate job'), 'UC-35': (0, 4, 'Execute writing'), 'UC-38': (0, 7.2, 'Upload product photos and QC'),
 'UC-36': (1, 5.0, 'Monitor and stop writing'), 'UC-37': (1, 6.0, 'Report incident'),
}
assoc = [('Technical Staff', u) for u in ['UC-31','UC-32','UC-33','UC-34','UC-35','UC-38']] + [('Fairino FR3 robot','UC-33'), ('Fairino FR3 robot','UC-35')]
rels = [('UC-36', 'UC-35', 'extend'), ('UC-37', 'UC-35', 'extend')]
if __name__ == '__main__':
    figure(actors, ucs, assoc, rels, 2, 8.4, 'AI-VHRS desktop app: production', '08-usecase-production.png')
