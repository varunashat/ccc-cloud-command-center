"""Run the real hosted CCC page and worker using synthetic Azure and Foundry data."""
import os
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import hub_jobs as hub
import server_app as server
from proposal import noventiq_ppt
from playwright.sync_api import expect, sync_playwright


def main():
    operator = 'pilot@example.invalid'
    tenant, subscription = str(uuid4()), str(uuid4())
    runs = []

    def azure(method, url, body=None, tenant=None):
        if '/subscriptions/' in url:
            return {'tenantId': tenant, 'subscriptionId': url.split('/subscriptions/')[1].split('?')[0],
                    'state': 'Enabled'}
        runs.append(body)
        return {'data': [{'name': 'synthetic-vm'}], 'totalRecords': 1}

    with (
        tempfile.TemporaryDirectory() as folder,
        patch.object(hub, 'ROOT', Path(folder) / 'hub'),
        patch.object(noventiq_ppt, 'ROOT', Path(folder) / 'ppt'),
        patch.dict(os.environ, {'CCC_SECRET': 'local-test-only-not-a-production-secret',
                                'CCC_ALLOWED_USERS': operator, 'CCC_CHAT_TASKS_ENABLED': '1'}),
        patch.object(hub.azure, 'make_caller', return_value=azure),
        patch.object(server.ai_assist, 'chat', return_value=('RUN_INVENTORY', 'mock-foundry')) as model,
        ThreadingHTTPServer(('127.0.0.1', 0), server.Handler) as http,
        sync_playwright() as playwright,
    ):
        serving = threading.Thread(target=http.serve_forever, daemon=True)
        serving.start()
        base = f'http://127.0.0.1:{http.server_port}'
        browser = playwright.chromium.launch(executable_path=os.environ.get("CCC_TEST_CHROMIUM"))
        try:
            context = browser.new_context()
            context.add_cookies([{'name': 'ccc_session', 'value': server.make_session(operator), 'url': base}])
            page = context.new_page()
            # The browser may only reach this local test server.
            page.route('**/*', lambda route: route.continue_() if route.request.url.startswith(base + '/') else route.abort())
            page.goto(base)
            page.get_by_text('Cloud Command Center chat', exact=True).click()
            page.evaluate("""([tenant, sub]) => {
              document.querySelector('#dc-tenant').add(new Option('Synthetic customer', tenant, true, true));
              const checkbox = document.createElement('input');
              checkbox.type = 'checkbox'; checkbox.checked = true;
              checkbox.className = 'dc-sub'; checkbox.value = sub;
              document.querySelector('#dc-sublist').append(checkbox);
            }""", [tenant, subscription])
            page.get_by_role('textbox', name='Message to Cloud Command Center').fill('Run an Azure infrastructure inventory')
            page.get_by_role('button', name='Plan Azure task').click()
            expect(page.get_by_text('Awaiting approval', exact=True)).to_be_visible()
            expect(page.get_by_text(subscription, exact=True)).to_be_visible()
            assert not list(hub.ROOT.glob('*/*/request.json'))
            page.get_by_role('button', name='Run for these subscriptions').click()
            expect(page.get_by_text('Queued. The cloud worker checks every five minutes.', exact=True)).to_be_visible()
            hub.process(lambda owner: azure)
            page.get_by_role('button', name='Refresh task status').click()
            expect(page.get_by_text('Completed', exact=True)).to_be_visible()
            expect(page.get_by_text('1 inventory row returned', exact=False)).to_be_visible()
            expect(page.get_by_text('Backup and recovery coverage requires vault', exact=False)).to_be_visible()
            assert len(runs) == 1 and runs[0]['subscriptions'] == [subscription]
            assert model.call_count == 1
            print('PASS: real signed-in dashboard chat → confirmation → cloud worker → verified result in chat.')
        finally:
            browser.close()
            http.shutdown()
            serving.join(timeout=5)


if __name__ == '__main__':
    main()
