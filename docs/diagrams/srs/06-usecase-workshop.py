"""Source of Figure 6 (use cases of Staff and Manager for order handling). Run: python3 06-usecase-workshop.py"""
from ucd import figure
actors = {'Staff': ('L', 3.0, ''), 'Manager': ('L', 8.3, ''),
          'Payment gateway': ('R', 4.0, 'external system'), 'Carrier': ('R', 6.2, 'external system'), 'Email service': ('R', 0.5, 'external system')}
ucs = {
 'UC-24': (0, 0, 'Review order'), 'UC-25': (0, 1, 'Prepare sketch'), 'UC-26': (0, 2, 'Create quotation'),
 'UC-27': (0, 3, 'Message customer'), 'UC-28': (0, 4, 'Confirm payment and refund'),
 'UC-29': (0, 5, 'Arrange delivery'), 'UC-30': (0, 6, 'Update ETA'),
 'UC-47': (0, 7.4, 'Assign Staff'), 'UC-41': (0, 8.4, 'Schedule production'), 'UC-44': (0, 9.4, 'Configure pricing and approve price changes'),
}
assoc = [('Staff', u) for u in ['UC-24','UC-25','UC-26','UC-27','UC-28','UC-29','UC-30']] + [('Manager', u) for u in ['UC-47','UC-41','UC-44','UC-27']] + [
    ('Payment gateway','UC-28'), ('Carrier','UC-29'), ('Email service','UC-24'), ('Email service','UC-26')]
rels = []
if __name__ == '__main__':
    figure(actors, ucs, assoc, rels, 1, 10.6, 'AI-VHRS website: order handling', '06-usecase-workshop.png')
