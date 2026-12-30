"""Integration tests against the four reviewed reports. No network required."""
from pathlib import Path
from tempfile import TemporaryDirectory
import shutil
import sys
import unittest

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.api.olist_app import create_app
from src.api.olist_evidence import FILES


class EvidenceAPI(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = staticmethod(create_app())

    async def asyncSetUp(self):
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),
                                        base_url="http://testserver")
        self.addAsyncCleanup(self.client.aclose)

    async def data(self, path):
        response = await self.client.get(path)
        self.assertEqual(response.status_code, 200, path)
        return response.json()

    async def test_health_and_console(self):
        self.assertEqual((await self.data('/health'))['verified_reports'], 4)
        self.assertIn('Delivery risk research', (await self.client.get('/')).text)
        self.assertEqual((await self.client.get('/docs')).status_code, 200)

    async def test_openapi_read_only(self):
        spec = await self.data('/openapi.json')
        self.assertEqual(len(spec['paths']), 5)
        self.assertTrue(all(set(v) == {'get'} for v in spec['paths'].values()))
        self.assertEqual((await self.client.post('/api/v1/decision')).status_code, 405)
        self.assertEqual((await self.client.get('/predict')).status_code, 404)

    async def test_decision(self):
        row = await self.data('/api/v1/decision')
        self.assertEqual((row['v1'], row['v2']), ('rejected', 'research_only'))
        self.assertFalse(row['operational_use'] or row['independent_v2_test'])

    async def test_holdout(self):
        s = await self.data('/api/v1/experiments/5G')
        self.assertEqual(s['role'], 'frozen_v1_holdout')
        self.assertEqual((s['eligible'], s['review_slots']), (12516, 1252))
        geo, timing, prior = s['results']
        self.assertEqual([geo['known_late_found'], timing['known_late_found'], prior['known_late_found']],
                         [40, 52, 58.13])
        self.assertLess(geo['precision_upper'], min(timing['precision_lower'], prior['precision_lower']))
        self.assertAlmostEqual(geo['precision_lower'], 0.03193)

    async def test_development_results(self):
        six = await self.data('/api/v1/experiments/6C')
        june = await self.data('/api/v1/experiments/6D')
        self.assertEqual((six['role'], june['role']), ('development', 'development'))
        self.assertEqual(len(six['results']) + len(june['results']), 7)
        self.assertEqual(six['results'][-1]['known_late_found'], 768)
        self.assertAlmostEqual(six['results'][-1]['precision_lower'], .19459)
        self.assertEqual(june['results'][-1]['known_late_found'], 22)
        self.assertAlmostEqual(june['results'][-1]['recall'], .4314)
        self.assertAlmostEqual(june['results'][-1]['brier'], .011444)

    async def test_signals_exclude_outcomes(self):
        for month, flag, k in [('2018-07', False, 616), ('2018-08', True, 661)]:
            signals = await self.data('/api/v1/monitoring/' + month)
            row = signals['current']
            self.assertTrue({'late', 'missed', 'found', 'outcomes', 'review_prompts'}.isdisjoint(row))
            self.assertEqual(row['review_slots'], k)
            self.assertEqual(signals['short_shift_alert'], flag)
            self.assertFalse(signals['score_shift_alert'])
            self.assertEqual(signals['uncovered_routes'], ['same_state'])

    async def test_scenario_does_not_change_scores(self):
        path = '/api/v1/monitoring/2018-08'
        initial = await self.data(path)
        changed = await self.data(path + '?short_limit_pp=20&score_limit=0.05')
        self.assertFalse(changed['short_shift_alert'])
        self.assertTrue(changed['score_shift_alert'])
        self.assertEqual(changed['current'], initial['current'])
        self.assertEqual(initial, await self.data(path))

    async def test_delayed_cohort(self):
        july = await self.data('/api/v1/outcomes/2018-07')
        aug = await self.data('/api/v1/outcomes/2018-08')
        self.assertEqual(july['metrics']['pending'], 18)
        self.assertEqual(july['metrics']['slots'], 602)
        self.assertFalse(july['metrics']['below_random_even_at_upper_bound'])
        self.assertTrue(aug['metrics']['below_random_even_at_upper_bound'])
        self.assertEqual(aug['metrics']['slots'], 650)
        self.assertEqual(aug['metrics']['missed'], 385)
        self.assertAlmostEqual(aug['recall'], 21/406)
        self.assertAlmostEqual(aug['expected_random_confirmed'], 650*406/6495)

    async def test_bad_requests(self):
        for path in ('experiments/7Z', 'outcomes/2018-06', 'monitoring/2018-08?score_limit=0',
                     'monitoring/2018-07?short_limit_pp=101', 'monitoring/2018-08?score_limit=nan'):
            self.assertEqual((await self.client.get('/api/v1/' + path)).status_code, 422)

    def test_missing_or_modified_reports(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            with self.assertRaisesRegex(ValueError, 'Cannot read'):
                create_app(folder)
            for name, _ in FILES.values():
                shutil.copyfile(ROOT / 'reports' / name, folder / name)
            (folder / FILES['8B'][0]).write_text('{}', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'differs'):
                create_app(folder)


if __name__ == '__main__':
    unittest.main(verbosity=2)
