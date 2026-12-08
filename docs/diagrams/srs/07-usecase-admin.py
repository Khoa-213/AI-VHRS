"""Source of Figure 7 (use cases of Manager and Admin for workshop management and administration). Run: python3 07-usecase-admin.py"""
from ucd import figure
actors = {'Manager': ('L', 2.0, ''), 'Admin': ('L', 6.3, '')}
ucs = {
 'UC-40': (0, 0, 'Manage robots'), 'UC-42': (0, 1, 'Manage materials and compatibility'), 'UC-43': (0, 2, 'Manage templates and styles'),
 'UC-45': (0, 3, 'View dashboard and reports'),
 'UC-48': (0, 4.4, 'Manage accounts and roles'), 'UC-49': (0, 5.4, 'Configure integrations'),
 'UC-50': (0, 6.4, 'Set system parameters'), 'UC-51': (0, 7.4, 'View audit log'),
}
assoc = [('Manager', u) for u in ['UC-40','UC-42','UC-43','UC-45']] + [('Admin', u) for u in ['UC-48','UC-49','UC-50','UC-51']]
if __name__ == '__main__':
    figure(actors, ucs, assoc, [], 1, 8.6, 'AI-VHRS website: management and administration', '07-usecase-admin.png')
