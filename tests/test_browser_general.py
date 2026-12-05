import unittest

import browser_agent as ba


def obs(*labels):
    return {'url': 'https://www.amazon.ae/', 'title': 't', 'text': '', 'elements': [{'id': i + 1, 'kind': 'button', 'label': l} for i, l in enumerate(labels)]}


class General(unittest.TestCase):
    def test_shopping_commit_is_held_even_if_task_says_buy(self):
        o = obs('Add to cart', 'Place your order', 'Search')
        pending = []
        ok, notes = ba.vet([{'do': 'click', 'id': 1}, {'do': 'click', 'id': 2}, {'do': 'click', 'id': 3}], o, 'buy the best shampoo', (), pending)
        self.assertEqual([a['id'] for a in ok], [1, 3])
        self.assertEqual(pending, ['place your order'])
        ok, _ = ba.vet([{'do': 'click', 'id': 2}], o, 'x', ('place your order',), [])
        self.assertEqual(len(ok), 1)

    def test_azure_pay_as_you_go_not_held(self):
        ok, _ = ba.vet([{'do': 'click', 'id': 1}], obs('Pay-as-you-go'), 'create vm', (), [])
        self.assertEqual(len(ok), 1)

    def test_goto_any_public_site_and_secret_fields_still_refused(self):
        o = {'url': 'https://github.com/', 'title': '', 'text': '', 'elements': [{'id': 1, 'kind': 'input', 'label': 'Password', 'type': 'password'}]}
        ok, notes = ba.vet([{'do': 'goto', 'url': 'https://github.com/varunashat'}, {'do': 'type', 'id': 1, 'text': 'x'}, {'do': 'goto', 'url': 'http://10.0.0.1/'}], o, 't', (), [])
        self.assertEqual([a['do'] for a in ok], ['goto'])
        self.assertEqual(len(notes), 2)


if __name__ == '__main__':
    unittest.main()
