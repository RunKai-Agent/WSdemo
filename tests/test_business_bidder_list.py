from tests.test_s1_events import BusinessEventTests


class BusinessBidderListTests(BusinessEventTests):
    def test_registered_choices_are_case_scoped_unique_and_paginated(self):
        endpoint = f'/api/cases/{self.case}/business-bidders'
        for lot, bidder, source in [('L1', 'A', 'second-platform'), ('L1', 'B', 'demo'), ('L2', 'C', 'demo')]:
            response = self.client.post(endpoint, json={'lot_id': lot, 'bidder_id': bidder, 'source_system': source})
            self.assertEqual(response.status_code, 200, response.text)
        first = self.client.get(endpoint, params={'limit': 2}).json()
        self.assertEqual(first, {'bidders': [{'lot_id': 'L1', 'bidder_id': 'A'}, {'lot_id': 'L1', 'bidder_id': 'B'}], 'has_more': True})
        self.assertEqual(self.client.get(endpoint, params={'limit': 2, 'offset': 2}).json(), {'bidders': [{'lot_id': 'L2', 'bidder_id': 'C'}], 'has_more': False})
        self.assertEqual(self.client.get(endpoint, params={'lot_id': 'L2'}).json()['bidders'], [{'lot_id': 'L2', 'bidder_id': 'C'}])
        other = self.client.post('/api/cases', json={'name': '空项目'}).json()['id']
        self.assertEqual(self.client.get(f'/api/cases/{other}/business-bidders').json(), {'bidders': [], 'has_more': False})
        self.assertEqual(self.client.get('/api/cases/absent/business-bidders').status_code, 404)
        for params in ({'limit': 201}, {'limit': 0}, {'offset': -1}):
            self.assertEqual(self.client.get(endpoint, params=params).status_code, 422)
