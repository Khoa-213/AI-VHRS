"""Source of Figure 5 (use cases of the Customer). Run: python3 05-usecase-customer.py"""
from ucd import figure
actors = {'Customer': ('L', 6.0, ''), 'Payment gateway': ('R', 8.5, 'external system'), 'Carrier': ('R', 11.0, 'external system')}
ucs = {
 'UC-05': (0, 0, 'Register account'), 'UC-01': (0, 1, 'Log in'),
 'UC-06': (0, 2, 'Browse services and templates'),
 'UC-07': (0, 3, 'Create order'), 'UC-13': (0, 5, 'Submit order'),
 'UC-14': (0, 6, 'Provide extra information'), 'UC-15': (0, 7, 'Review sketch and quotation'),
 'UC-16': (0, 8, 'Pay deposit'), 'UC-17': (0, 9, 'Track order'),
 'UC-18': (0, 10, 'Accept product or request rewrite'), 'UC-19': (0, 11, 'Choose delivery and pay balance'),
 'UC-20': (0, 12, 'Confirm receipt and review'), 'UC-21': (0, 13, 'Cancel order'),
 'UC-08': (1, 2, 'Upload original image'), 'UC-11': (1, 3, 'Select materials'), 'UC-10': (1, 4, 'Compose template writing'),
 'UC-12': (1, 5, 'Get price estimate'), 'UC-53': (1, 7, 'Accept privacy policy'),
}
primary = ['UC-05','UC-01','UC-06','UC-07','UC-13','UC-14','UC-15','UC-16','UC-17','UC-18','UC-19','UC-20','UC-21']
assoc = [('Customer', u) for u in primary] + [('Payment gateway', 'UC-16'), ('Payment gateway', 'UC-19'), ('Carrier', 'UC-19')]
rels = [('UC-07', 'UC-11', 'include'), ('UC-13', 'UC-12', 'include'), ('UC-15', 'UC-53', 'include'),
        ('UC-08', 'UC-07', 'extend'), ('UC-10', 'UC-07', 'extend')]
if __name__ == '__main__':
    figure(actors, ucs, assoc, rels, 2, 14.3, 'AI-VHRS website: Customer', '05-usecase-customer.png')
