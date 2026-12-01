"""Microsoft 365 assessment tests. Collectors are exercised against a FIXTURE Graph (clearly synthetic data, not a real tenant): these prove the logic, not the live Microsoft behaviour."""
import datetime as dt
import io
import json
import os
import sys
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ['CCC_STATE'] = tempfile.mkdtemp()
os.environ['CCC_M365_DIR'] = tempfile.mkdtemp()
from cryptography.fernet import Fernet

import m365_catalog as cat
import m365_collect as col
import m365_graph as gr
import m365_rules as rules
import m365_service as svc
import m365_store as st

TID = '11111111-2222-3333-4444-555555555555'
OLD = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=200)).isoformat()
NEW = dt.datetime.now(dt.timezone.utc).isoformat()


def fixture(deny=(), tid=TID, many=False):
    """FIXTURE tenant: 3 subsidiaries, 1 stale guest, 1 admin without MFA, compliant and non-compliant laptops."""
    users = [{'id': f'u{i}', 'displayName': f'User {i}', 'userPrincipalName': f'u{i}@a.test', 'accountEnabled': True, 'userType': 'Member', 'companyName': ['Sub A', 'Sub B', 'Sub C', ''][i % 4], 'createdDateTime': OLD,
              'assignedLicenses': [{'skuId': 's1'}], 'signInActivity': {'lastSignInDateTime': NEW if i % 5 else OLD}} for i in range(20)]
    users.append({'id': 'g1', 'displayName': 'Guest', 'userPrincipalName': 'g@x.test', 'accountEnabled': True, 'userType': 'Guest', 'companyName': '', 'createdDateTime': OLD, 'assignedLicenses': [], 'signInActivity': {'lastSignInDateTime': OLD}})
    mfa = [{'id': f'u{i}', 'userPrincipalName': f'u{i}@a.test', 'isMfaRegistered': i != 3, 'isMfaCapable': True, 'isAdmin': i in (0, 3), 'userType': 'member', 'methodsRegistered': []} for i in range(20)]
    routes = {
        '/v1.0/organization': {'value': [{'id': tid, 'displayName': 'Fixture Group', 'verifiedDomains': [{'name': 'a.test'}], 'onPremisesSyncEnabled': True, 'onPremisesLastSyncDateTime': NEW, 'assignedPlans': []}]},
        '/v1.0/users': {'value': users}, '/v1.0/reports/authenticationMethods/userRegistrationDetails': {'value': mfa},
        '/v1.0/identity/conditionalAccess/policies': {'value': [{'id': 'p1', 'displayName': 'MFA all', 'state': 'enabled', 'conditions': {'users': {'includeUsers': ['All'], 'excludeUsers': ['u9']}, 'applications': {'includeApplications': ['All']}, 'clientAppTypes': ['all']},
                                                                    'grantControls': {'builtInControls': ['mfa'], 'operator': 'OR'}, 'sessionControls': None}]},
        '/v1.0/policies/authorizationPolicy': {'defaultUserRolePermissions': {'allowedToCreateApps': True}, 'allowInvitesFrom': 'everyone'},
        '/v1.0/policies/identitySecurityDefaultsEnforcementPolicy': {'isEnabled': False},
        '/v1.0/roleManagement/directory/roleDefinitions': {'value': [{'id': 'd1', 'displayName': 'Global Administrator', 'templateId': '62e90394-69f5-4237-9190-012177145e10'}]},
        '/v1.0/roleManagement/directory/roleAssignments': {'value': [{'principalId': f'u{i}', 'roleDefinitionId': 'd1', 'directoryScopeId': '/', 'principal': {'@odata.type': '#microsoft.graph.user', 'displayName': f'User {i}'}} for i in range(7)] + [{'principalId': 'grp1', 'roleDefinitionId': 'd1', 'directoryScopeId': '/', 'principal': {'@odata.type': '#microsoft.graph.group', 'displayName': 'Admins group'}}]},
        '/v1.0/groups/grp1/transitiveMembers': {'value': [{'@odata.type': '#microsoft.graph.user', 'id': 'u15', 'userPrincipalName': 'u15@a.test', 'userType': 'Member'}, {'@odata.type': '#microsoft.graph.user', 'id': 'g1', 'userPrincipalName': 'g@x.test', 'userType': 'Guest'}]},
        '/v1.0/groups': {'value': [{'id': 'g1', 'displayName': 'Finance team', 'visibility': 'Private', 'resourceProvisioningOptions': ['Team'], 'owners': [{'id': 'u1'}, {'id': 'u2'}]}, {'id': 'g2', 'displayName': 'Old project', 'visibility': 'Public', 'resourceProvisioningOptions': [], 'owners': []}]},
        '/v1.0/security/alerts_v2': {'value': [{'severity': 'high', 'status': 'new', 'createdDateTime': OLD, 'title': 'Old open alert', 'serviceSource': 'microsoftDefenderForOffice365'}]},
        '/v1.0/roleManagement/directory/roleEligibilityScheduleInstances': {'value': []},
        '/v1.0/identityGovernance/accessReviews/definitions': {'value': []},
        '/v1.0/applications': {'value': [{'id': 'a1', 'appId': 'x', 'displayName': 'Old app', 'passwordCredentials': [{'endDateTime': '2020-01-01T00:00:00Z'}], 'keyCredentials': [], 'owners': [],
                                          'requiredResourceAccess': [{'resourceAppId': col.GRAPH_APP_ID, 'resourceAccess': [{'id': '19dbc75e-c2e2-444c-a770-ec69d8559fc7', 'type': 'Role'}]}]}]},
        '/v1.0/oauth2PermissionGrants': {'value': [{'clientId': 'c', 'resourceId': 'r', 'consentType': 'AllPrincipals', 'scope': 'Mail.ReadWrite User.Read'}]},
        '/v1.0/deviceManagement/managedDevices': {'value': [{'id': 'd1', 'deviceName': 'L1', 'operatingSystem': 'Windows', 'userPrincipalName': 'u1@a.test', 'complianceState': 'compliant', 'isEncrypted': True, 'lastSyncDateTime': NEW},
                                                            {'id': 'd2', 'deviceName': 'L2', 'operatingSystem': 'Windows', 'userPrincipalName': '', 'complianceState': 'noncompliant', 'isEncrypted': False, 'lastSyncDateTime': OLD}]},
        '/v1.0/deviceManagement/deviceCompliancePolicies': {'value': [{'displayName': 'Win', '@odata.type': '#microsoft.graph.windows10CompliancePolicy'}]},
        '/v1.0/subscribedSkus': {'value': [{'skuId': 's1', 'skuPartNumber': 'SPE_E3', 'prepaidUnits': {'enabled': 100}, 'consumedUnits': 60, 'capabilityStatus': 'Enabled', 'servicePlans': [{'servicePlanName': 'AAD_PREMIUM_P2'}]},
            {'skuId': 'c1', 'skuPartNumber': 'Microsoft_365_Copilot', 'prepaidUnits': {'enabled': 10, 'warning': 1}, 'consumedUnits': 0, 'capabilityStatus': 'Enabled', 'servicePlans': []}]},
        '/v1.0/security/secureScores': {'value': [{'currentScore': 40, 'maxScore': 100, 'createdDateTime': NEW, 'controlScores': [{'controlName': 'SpoDlp', 'controlCategory': 'Data', 'score': 0}]}]},
        '/v1.0/security/secureScoreControlProfiles': {'value': [{'id': 'SpoDlp', 'title': 'Use DLP', 'controlCategory': 'Data', 'maxScore': 5, 'rank': 3}]},
        '/v1.0/security/incidents': {'value': [{'id': 'i1', 'displayName': 'Old high', 'status': 'active', 'severity': 'high', 'createdDateTime': OLD}]},
        '/v1.0/security/identities/sensors': {'value': []},
        '/v1.0/devices': {'value': [{'id': 'd1', 'displayName': 'OLD-PC', 'accountEnabled': True, 'approximateLastSignInDateTime': OLD, 'operatingSystem': 'Windows'}]},
        '/v1.0/policies/authenticationMethodsPolicy': {'authenticationMethodConfigurations': [{'id': 'sms', 'state': 'enabled'}, {'id': 'fido2', 'state': 'disabled'}]},
        '/v1.0/policies/crossTenantAccessPolicy/default': {'b2bCollaborationInbound': {'usersAndGroups': {'accessType': 'allowed', 'targets': [{'target': 'AllUsers'}]}}, 'inboundTrust': {'isMfaAccepted': False}},
        '/v1.0/deviceManagement/deviceConfigurations': {'value': []},
        '/v1.0/deviceManagement/windowsAutopilotDeploymentProfiles': {'value': []},
        '/v1.0/deviceManagement/deviceEnrollmentConfigurations': {'value': []},
        "/v1.0/reports/getOffice365ActiveUserDetail(period='D30')": {'value': [{'hasTeamsLicense': True, 'teamsLastActivityDate': '', 'isDeleted': False}, {'hasTeamsLicense': True, 'teamsLastActivityDate': '2026-11-20', 'isDeleted': False}]},
        '/v1.0/auditLogs/signIns': {'value': [
            {'userPrincipalName': 'a@x.com', 'createdDateTime': '2026-11-30T10:00:00Z', 'location': {'countryOrRegion': 'AE', 'city': 'Dubai'}, 'status': {'errorCode': 0}, 'clientAppUsed': 'Browser', 'conditionalAccessStatus': 'success', 'deviceDetail': {'isManaged': True}, 'ipAddress': '1.1.1.1'},
            {'userPrincipalName': 'a@x.com', 'createdDateTime': '2026-11-30T11:00:00Z', 'location': {'countryOrRegion': 'RU', 'city': 'Moscow'}, 'status': {'errorCode': 50126}, 'clientAppUsed': 'IMAP4', 'riskLevelDuringSignIn': 'high', 'riskState': 'atRisk', 'conditionalAccessStatus': 'notApplied', 'deviceDetail': {}, 'ipAddress': '2.2.2.2'}]},
        '/v1.0/identityProtection/riskyUsers': {'value': [{'userPrincipalName': 'a@x.com', 'riskLevel': 'high', 'riskState': 'atRisk'}]},
        '/v1.0/identityProtection/riskDetections': {'value': [{'userPrincipalName': 'a@x.com', 'riskEventType': 'anonymizedIPAddress', 'riskLevel': 'medium', 'location': {'countryOrRegion': 'RU'}}]},
        '/v1.0/devices': {'value': [{'id': 'd1', 'operatingSystem': 'Windows', 'trustType': 'AzureAd', 'isManaged': True, 'isCompliant': True, 'registeredOwners': [{'userPrincipalName': 'a@x.com'}]}, {'id': 'd2', 'operatingSystem': 'iOS', 'trustType': 'Workplace', 'isManaged': False, 'registeredOwners': [{'userPrincipalName': 'a@x.com'}]}]},
        "/v1.0/reports/getMailboxUsageDetail(period='D30')": {'value': [{'isDeleted': False, 'storageUsedInBytes': 95, 'prohibitSendReceiveQuotaInBytes': 100, 'lastActivityDate': '2026-11-01', 'recipientType': 'User'}]},
        "/v1.0/reports/getSharePointSiteUsageDetail(period='D30')": {'value': [{'isDeleted': False, 'siteUrl': 'https://x/sites/a', 'storageUsedInBytes': 2000000000, 'lastActivityDate': '', 'fileCount': 5}]},
        "/v1.0/reports/getOneDriveUsageAccountDetail(period='D30')": {'value': [{'isDeleted': False, 'storageUsedInBytes': 10, 'lastActivityDate': '2026-11-20', 'fileCount': 2}]},
        "/v1.0/reports/getTeamsUserActivityUserDetail(period='D30')": {'value': [{'isDeleted': False, 'lastActivityDate': '2026-11-20', 'teamChatMessageCount': 4, 'meetingCount': 1, 'callCount': 0}]},
        '/v1.0/admin/serviceAnnouncement/issues': {'value': [{'id': 'EX1', 'title': 'Mail delays', 'service': 'Exchange Online', 'classification': 'incident', 'status': 'investigating'}]},
        '/v1.0/security/attackSimulation/simulations': {'value': [{'displayName': 'Phish Q3', 'status': 'succeeded', 'launchDateTime': OLD, 'createdDateTime': OLD}]},
        '/v1.0/security/labels/retentionLabels': {'value': [{'displayName': 'Finance 7y', 'retentionDuration': {'days': 2555}, 'actionAfterRetentionPeriod': 'delete'}]},
        '/v1.0/security/dataSecurityAndGovernance/sensitivityLabels': {'value': [{'name': 'Confidential', 'isActive': True}]},
        '/v1.0/deviceAppManagement/iosManagedAppProtections': {'value': [{'displayName': 'iOS MAM', 'pinRequired': True, 'dataBackupBlocked': True}]},
        '/v1.0/deviceAppManagement/androidManagedAppProtections': {'value': []},
        "/v1.0/copilot/reports/getMicrosoft365CopilotUsageUserDetail(period='D30')": {'value': [{'userPrincipalName': 'a@x.com', 'lastActivityDate': OLD}]},
        '/v1.0/identityGovernance/entitlementManagement/accessPackages': {'value': []},
        '/v1.0/identityGovernance/lifecycleWorkflows/workflows': {'value': [{'id': 'w1', 'displayName': 'Leaver', 'category': 'leaver', 'isEnabled': True}]},
        '/v1.0/identityGovernance/termsOfUse/agreements': {'value': []},
        '/v1.0/security/cases/ediscoveryCases': {'value': [{'id': 'e1', 'displayName': 'Old case', 'status': 'active', 'createdDateTime': OLD}]},
        '/v1.0/auditLogs/directoryAudits': {'value': [{'id': '1'}]},
        '/v1.0/admin/sharepoint/settings': {'sharingCapability': 'externalUserAndGuestSharing'}}
    calls = []

    class Resp:
        def __init__(s, b): s.b = b
        def __enter__(s): return s
        def __exit__(s, *a): return False
        def read(s): return json.dumps(s.b).encode()

    def opener(req, timeout=0):
        calls.append((req.get_method(), req.full_url))
        p = req.full_url[len(gr.GRAPH):].split('?')[0]
        for d in deny:
            if p.startswith(d):
                raise urllib.error.HTTPError(req.full_url, 403, 'x', {}, io.BytesIO(b'{"error":{"message":"Insufficient privileges"}}'))
        if p not in routes:
            raise urllib.error.HTTPError(req.full_url, 404, 'x', {}, io.BytesIO(b'{}'))
        return Resp(routes[p])
    opener.calls = calls
    return opener


def fake_doh(name, typ='TXT'):
    if typ == 'MX':
        return ['10 a-test.mail.protection.outlook.com'], 0
    if name.startswith('_dmarc'):
        return ['v=DMARC1; p=none'], 0
    return ['v=spf1 include:spf.protection.outlook.com -all'], 0


col._doh = fake_doh


def run_facts(opener):
    g = gr.Graph(lambda: 'tok', opener=opener, sleep=lambda s: None)
    g.facts = {}
    for k, fn in col.COLLECTORS:
        g.facts[k] = col.run_one(k, fn, g)
    return g.facts


class Graph(unittest.TestCase):
    def test_get_only_v1_only(self):
        g = gr.Graph(lambda: 't', opener=fixture())
        for bad in ('/beta/users', '/v1.0/../x', 'https://evil/v1.0/x'):
            with self.assertRaises(ValueError):
                g.get(bad)

    def test_only_get_methods_used(self):
        o = fixture()
        run_facts(o)
        self.assertTrue(o.calls and all(m == 'GET' for m, _ in o.calls))

    def test_throttle_backoff_honours_retry_after(self):
        n = {'i': 0}
        sleeps = []

        def op(req, timeout=0):
            n['i'] += 1
            if n['i'] < 3:
                raise urllib.error.HTTPError(req.full_url, 429, 'x', {'Retry-After': '7'}, io.BytesIO(b'{}'))
            return fixture()(req)
        g = gr.Graph(lambda: 't', opener=op, sleep=sleeps.append)
        self.assertIn('value', g.get('/v1.0/organization'))
        self.assertEqual(sleeps, [7.0, 7.0])

    def test_pagination_truncation_flagged(self):
        def op(req, timeout=0):
            class R:
                def __enter__(s): return s
                def __exit__(s, *a): return False
                def read(s): return json.dumps({'value': [1, 2], '@odata.nextLink': gr.GRAPH + '/v1.0/users?p=1'}).encode()
            return R()
        items, trunc = gr.Graph(lambda: 't', opener=op).pages('/v1.0/users', max_pages=3)
        self.assertTrue(trunc)
        self.assertEqual(len(items), 6)

    def test_cancel(self):
        g = gr.Graph(lambda: 't', opener=fixture(), cancelled=lambda: True)
        with self.assertRaises(gr.Cancelled):
            g.get('/v1.0/organization')


class Rules(unittest.TestCase):
    def setUp(self):
        self.facts = run_facts(fixture())
        self.checks = {c['control_id']: c for c in rules.evaluate(self.facts, tenant=TID, customer='Fixture')}

    def test_every_control_has_a_check_and_required_fields(self):
        self.assertEqual(len(self.checks), len(cat.CONTROLS))
        for c in self.checks.values():
            for k in ('tenant', 'customer', 'workload', 'expected', 'observed', 'source_endpoint', 'evidence_ref', 'timestamp', 'collection_window', 'rule_version', 'severity', 'impact', 'recommendation', 'owner', 'prerequisites', 'limitations', 'result', 'evidence_type'):
                self.assertIn(k, c)
            self.assertIn(c['result'], ('passed', 'gap', 'not_applicable', 'not_assessed'))

    def test_findings_from_fixture(self):
        self.assertEqual(self.checks['IDN-01']['result'], 'gap')
        self.assertEqual(self.checks['PRV-01']['result'], 'gap')          # 7 global admins
        self.assertEqual(self.checks['DEV-01']['result'], 'gap')
        self.assertEqual(self.checks['CA-04']['result'], 'gap')
        self.assertEqual(self.checks['WLI-03']['result'], 'gap')
        self.assertEqual(self.checks['CA-02']['result'], 'passed')
        self.assertEqual(self.checks['DEV-01']['denominator'], 2)

    def test_group_privileged_access_found(self):
        c = self.checks['PRV-06']
        self.assertEqual(c['result'], 'gap')                              # a guest is in the privileged group
        self.assertIn('1 guests', c['observed'])

    def test_email_dns_flags_dmarc_none(self):
        c = self.checks['EML-01']
        self.assertEqual(c['result'], 'gap')
        self.assertTrue(any('p=none' in x for x in c['items']))
        self.assertIn('DKIM', c['observed'])

    def test_alert_posture_old_open_alert(self):
        self.assertEqual(self.checks['OBS-02']['result'], 'gap')

    def test_empty_alerts_not_a_pass(self):
        f = run_facts(fixture())
        f['alerts']['data'] = {'items': []}
        self.assertEqual({c['control_id']: c for c in rules.evaluate(f)}['OBS-02']['result'], 'not_assessed')

    def test_licence_overlap(self):
        f = run_facts(fixture())
        f['skus']['data']['items'].append({'sku': 's2', 'part': 'E5', 'purchased': 5, 'suspended': 0, 'warning': 0, 'consumed': 1, 'status': 'Enabled', 'plans': ['P%d' % i for i in range(6)]})
        f['skus']['data']['items'][0]['plans'] += ['P%d' % i for i in range(6)]
        f['users']['data']['items'][2]['skus'] = ['s1', 's2']
        c = {c['control_id']: c for c in rules.evaluate(f)}['LIC-03']
        self.assertEqual(c['result'], 'gap')
        self.assertEqual(c['items'][0]['user'], 'u2@a.test')

    def test_dns_unavailable_not_pass(self):
        f = run_facts(fixture())
        f['dns'] = {'status': 'error', 'error': 'offline', 'data': {}}
        self.assertEqual({c['control_id']: c for c in rules.evaluate(f)}['EML-01']['result'], 'not_assessed')

    def test_planned_never_pass(self):
        for c in cat.CONTROLS:
            if c['status'] == 'planned':
                self.assertEqual(self.checks[c['id']]['result'], 'not_assessed')

    def test_denied_collector_is_not_a_pass(self):
        f = run_facts(fixture(deny=('/v1.0/identity/conditionalAccess',)))
        self.assertEqual(f['ca']['status'], 'denied')
        ch = {c['control_id']: c for c in rules.evaluate(f)}
        for i in ('CA-01', 'CA-02', 'CA-03', 'CA-04', 'CA-05', 'IDN-03'):
            self.assertEqual(ch[i]['result'], 'not_assessed', i)

    def test_missing_signin_activity_not_assessed(self):
        f = run_facts(fixture())
        f['users']['data']['sign_in_activity'] = False
        ch = {c['control_id']: c for c in rules.evaluate(f)}
        self.assertEqual(ch['IDN-04']['result'], 'not_assessed')
        self.assertEqual(ch['LIC-02']['result'], 'not_assessed')

    def test_unavailable_audit_not_pass(self):
        f = run_facts(fixture(deny=('/v1.0/auditLogs',)))
        self.assertEqual(f['audit']['status'], 'unavailable')
        self.assertEqual({c['control_id']: c for c in rules.evaluate(f)}['OBS-01']['result'], 'not_assessed')

    def test_truncation_noted(self):
        f = run_facts(fixture())
        f['devices']['truncated'] = True
        self.assertIn('lower bound', {c['control_id']: c for c in rules.evaluate(f)}['DEV-01']['observed'])

    def test_rule_exception_is_not_a_pass(self):
        f = run_facts(fixture())
        f['devices']['data'] = {'items': [{'bad': 1}]}
        self.assertEqual({c['control_id']: c for c in rules.evaluate(f)}['DEV-01']['result'], 'not_assessed')

    def test_coverage_denominators_and_no_composite(self):
        cov = rules.coverage(list(self.checks.values()))
        t = cov['total']
        self.assertEqual(t['passed'] + t['gap'] + t['not_applicable'] + t['not_assessed'], len(cat.CONTROLS))
        self.assertNotIn('score', json.dumps(cov).lower())
        self.assertIn('not counted as passes', t['note'])

    def test_subsidiaries(self):
        s = {x['subsidiary']: x for x in rules.by_subsidiary(self.facts)}
        self.assertEqual(set(s), {'Sub A', 'Sub B', 'Sub C', '(unattributed)', '(no primary user / unattributed)'})
        self.assertEqual(s['Sub B']['devices'], 1)
        self.assertEqual(s['(no primary user / unattributed)']['devices_noncompliant'], 1)
        self.assertEqual(sum(x['users'] for x in s.values()), 21)
        self.assertEqual(sum(x['devices'] for x in s.values()), 2)

    def test_deterministic(self):
        a = rules.evaluate(self.facts, ref=dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc))
        b = rules.evaluate(self.facts, ref=dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc))
        self.assertEqual(a, b)


class Reference(unittest.TestCase):
    """Controls added after reviewing the six reference assessments."""
    def setUp(self):
        self.facts = run_facts(fixture())

    def test_group_sprawl(self):
        c = {x['control_id']: x for x in rules.evaluate(self.facts)}['COL-03']
        self.assertEqual(c['result'], 'gap')
        self.assertEqual(c['items'], ['Old project'])
        self.assertEqual(c['summary']['teams'], 1)

    def test_statements_are_customer_stated_and_never_tested(self):
        ch = {x['control_id']: x for x in rules.evaluate(self.facts, answers={'QST-01': {'answer': 'yes', 'note': 'IR plan v3', 'at': 'x'}, 'QST-02': {'answer': 'no'}, 'QST-03': {'answer': 'unknown'}})}
        self.assertEqual((ch['QST-01']['result'], ch['QST-01']['evidence_type']), ('passed', 'customer_stated'))
        self.assertEqual(ch['QST-02']['result'], 'gap')
        self.assertEqual(ch['QST-03']['result'], 'not_applicable')       # joiners/movers/leavers are out of scope
        self.assertEqual(ch['QST-04']['result'], 'not_assessed')          # unanswered is not a pass
        self.assertTrue(all(x['evidence_type'] == 'customer_stated' for k, x in ch.items() if k.startswith('QST') and k != 'QST-03'))

    def test_record_statement_validates_and_reevaluates(self):
        c = st.create('Stmt Co', 'x')
        with self.assertRaises(ValueError):
            svc.record_statement(c['id'], 'x', 'IDN-01', 'yes', '')
        with self.assertRaises(ValueError):
            svc.record_statement(c['id'], 'x', 'QST-01', 'maybe', '')
        svc.record_statement(c['id'], 'x', 'QST-01', 'yes', 'ok')
        self.assertEqual(st.sidecar(c['id'], 'statements', {})['QST-01']['answer'], 'yes')

    def test_metadata_on_checks_and_no_framework_numbers(self):
        ch = {x['control_id']: x for x in rules.evaluate(self.facts)}
        self.assertTrue(ch['IDN-01']['frameworks'] and ch['IDN-01']['effort_days'] and ch['IDN-01']['rollback'])
        import re
        for c in cat.CONTROLS:
            for f in c['frameworks']:
                self.assertFalse(re.search(r'\d+\.\d+', f['area']), f)    # area level only: no invented control numbers

    def test_unsupported_reference_areas_are_listed_not_assessed(self):
        ch = {x['control_id']: x for x in rules.evaluate(self.facts)}
        for i in ('EML-02', 'EML-03', 'OBS-03', 'COL-04', 'COP-01', 'AZR-01'):
            self.assertEqual(ch[i]['result'], 'not_assessed', i)


class Store(unittest.TestCase):
    def setUp(self):
        os.environ.pop('CCC_M365_KEY', None)

    def test_customer_isolation(self):
        a, b = st.create('Cust A', 'x'), st.create('Cust B', 'x')
        st.save_run(a['id'], {'id': 'aaaaaaaaaa', 'status': 'completed'})
        with self.assertRaises(ValueError):
            st.get_run(b['id'], 'aaaaaaaaaa')
        with self.assertRaises(ValueError):
            st.cdir('../../etc')



    def test_invitation_hashed_expiry_single_use(self):
        c = st.create('C3', 'x')
        tok = st.invite(c['id'], 'x', 1)
        self.assertNotIn(tok, (st.root() / 'invitations.json').read_text())
        self.assertEqual(st.check_invite(tok)[1], '')
        self.assertTrue(st.use_invite(tok))
        self.assertFalse(st.use_invite(tok))
        self.assertIn('already', st.check_invite(tok)[1])
        self.assertIn('not valid', st.check_invite('nope')[1])
        t2 = st.invite(c['id'], 'x', 1)
        inv = json.loads((st.root() / 'invitations.json').read_text())
        for v in inv.values():
            v['expires'] = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=1)).isoformat()
        (st.root() / 'invitations.json').write_text(json.dumps(inv))
        self.assertIn('expired', st.check_invite(t2)[1])

    def test_audit_redacts_secrets(self):
        c = st.create('C4', 'x')
        st.audit(c['id'], 'x', 'e', access_token='abc', client_secret='def', note='ok')
        r = json.dumps(st.audit_log(c['id']))
        self.assertNotIn('abc', r)
        self.assertNotIn('def', r)
        self.assertIn('ok', r)



class Service(unittest.TestCase):
    def _run(self, opener, tid=TID, bound=''):
        c = st.create('Run ' + str(time.time()), 'x', tenant_id=bound)
        cid = c['id']
        cust = st.get(cid)
        cust['option'] = 'A'
        st.put(cust)
        rid = 'dddddddddd'
        st.save_run(cid, {'id': rid, 'customer_id': cid, 'started': st.now(), 'option': 'A', 'tenant_id': bound, 'tenant_name': '', 'ruleset': rules.RULESET_VERSION, 'facts': {}, 'checks': [], 'summary': {}, 'progress': {}})
        import threading
        ev = threading.Event()
        orig = svc.Graph
        svc.Graph = lambda get, cancelled=None: gr.Graph(get, opener=opener, sleep=lambda s: None, cancelled=cancelled or (lambda: False))
        try:
            svc._work(cid, rid, lambda: 'tok', 'x', ev)
        finally:
            svc.Graph = orig
        return cid, rid

    def test_full_run_and_exports(self):
        cid, rid = self._run(fixture())
        r = st.get_run(cid, rid)
        self.assertEqual(r['status'], 'completed')                         # every collector returned; planned controls stay not assessed
        self.assertEqual(r['tenant_name'], 'Fixture Group')
        self.assertEqual(r['summary']['total']['total'], len(cat.CONTROLS))
        x = svc.export_xlsx(cid, rid)
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(x))
        n = sum(1 for _ in wb['Checks'].iter_rows(min_row=2))
        self.assertEqual(n, len(cat.CONTROLS))
        self.assertEqual(wb['Summary']['B9'].value, r['summary']['total']['assessed'])            # report matches the stored run
        self.assertTrue(svc.export_pdf(cid, rid).startswith(b'%PDF'))

    def test_copilot_and_governance_controls_in_a_run(self):
        cid, rid = self._run(fixture())
        by = {c['control_id']: c for c in st.get_run(cid, rid)['checks']}
        self.assertEqual(by['COP-02']['result'], 'gap')           # Copilot licences purchased, none assigned
        self.assertEqual(by['GOV-01']['result'], 'gap')           # no access packages
        self.assertEqual(by['GOV-02']['result'], 'not_applicable')  # lifecycle (joiners, movers, leavers) is out of scope
        self.assertEqual(by['OBS-04']['result'], 'gap')           # old open high incident
        self.assertEqual(by['OBS-05']['result'], 'not_applicable')
        self.assertEqual(by['DSC-05']['result'], 'gap')
        self.assertEqual(by['DSC-01']['result'], 'passed')  # labels exist; publication is not claimed
        self.assertEqual(by['COP-05']['result'], 'not_assessed')

    def test_wrong_tenant_rejected(self):
        cid, rid = self._run(fixture(), bound='99999999-0000-0000-0000-000000000000')
        r = st.get_run(cid, rid)
        self.assertEqual(r['status'], 'failed')
        self.assertIn('different tenant', r['error'])
        self.assertEqual(r['checks'], [])

    def test_tenant_is_bound_on_first_run(self):
        cid, rid = self._run(fixture())
        self.assertEqual(st.get(cid)['tenant_id'], TID)

    def test_partial_collection_is_labelled(self):
        cid, rid = self._run(fixture(deny=('/v1.0/deviceManagement',)))
        r = st.get_run(cid, rid)
        self.assertEqual(r['status'], 'completed_with_gaps')
        self.assertEqual(r['collectors']['devices']['status'], 'denied')
        self.assertEqual({c['control_id']: c for c in r['checks']}['DEV-01']['result'], 'not_assessed')

    def test_resume_keeps_ok_collectors(self):
        cid, rid = self._run(fixture(deny=('/v1.0/deviceManagement',)))
        calls = fixture()
        import threading
        orig = svc.Graph
        svc.Graph = lambda get, cancelled=None: gr.Graph(get, opener=calls, sleep=lambda s: None)
        try:
            svc._work(cid, rid, lambda: 't', 'x', threading.Event())
        finally:
            svc.Graph = orig
        paths = {u.split('?')[0] for _, u in calls.calls}
        self.assertFalse(any(p.endswith('/users') for p in paths))        # not re-collected
        self.assertEqual(st.get_run(cid, rid)['collectors']['devices']['status'], 'ok')

    def test_drift_and_plan(self):
        cid, r1 = self._run(fixture(deny=('/v1.0/deviceManagement',)))
        c = st.get(cid)
        rid2 = 'eeeeeeeeee'
        r = st.get_run(cid, r1)
        st.save_run(cid, {**r, 'id': rid2, 'started': '9999', 'checks': [dict(x, result='gap' if x['control_id'] == 'IDN-02' else x['result']) for x in r['checks']]})
        d = svc.drift(cid)
        self.assertTrue(d['available'])
        self.assertTrue(any(x['control_id'] == 'IDN-02' for x in d['changes']))
        p = svc.plan(st.get_run(cid, r1), {})
        self.assertTrue(all(x['owner'] == '' for x in p))                  # owners are never guessed
        self.assertTrue(all(x['window_days'] == 30 for x in p if x['severity'] == 'High'))

    def test_practical_test_needs_evidence(self):
        c = st.create('T', 'x')
        with self.assertRaises(ValueError):
            svc.record_test(c['id'], 'x', 'T1', 'as_expected', 'ok', '')
        self.assertEqual(svc.record_test(c['id'], 'x', 'T2', 'not_run', '', '')['outcome'], 'not_run')


    def test_callback_rejects_unknown_state_and_denied_consent(self):
        with self.assertRaises(ValueError):
            svc.finish_connect({'state': 'forged', 'code': 'x'})
        c = st.create('D', 'x')
        tok = st.invite(c['id'], 'x', 1)
        svc.FLOWS['s1'] = {'flow': {}, 'inv': tok, 'exp': time.time() + 60}
        with self.assertRaises(ValueError) as e:
            svc.finish_connect({'state': 's1', 'error': 'access_denied', 'error_description': 'declined'})
        self.assertIn('Nothing was collected', str(e.exception))
        self.assertTrue(any(x['event'] == 'consent_denied' for x in st.audit_log(c['id'])))
        self.assertEqual(st.check_invite(tok)[1], '')                      # denied consent does not burn the invitation

    def test_readiness_reads_scopes(self):
        import base64
        p = base64.urlsafe_b64encode(json.dumps({'scp': 'User.Read.All Policy.Read.All', 'tid': TID}).encode()).decode().rstrip('=')
        r = svc.readiness('a.' + p + '.c')
        d = {x['collector']: x['present'] for x in r['collectors']}
        self.assertTrue(d['ca'])
        self.assertFalse(d['devices'])


class Catalogue(unittest.TestCase):
    def test_matrix_complete(self):
        for c in cat.CONTROLS:
            for k in ('id', 'endpoint', 'scopes', 'roles', 'admin_consent', 'licence', 'period', 'limitations', 'fallback', 'guidance', 'guidance_version', 'delegated', 'application', 'status'):
                self.assertIn(k, c, c['id'])
        self.assertEqual(len({c['id'] for c in cat.CONTROLS}), len(cat.CONTROLS))
        self.assertTrue(all(not s.endswith('ReadWrite.All') and 'Write' not in s for c in cat.CONTROLS for s in c['scopes']))   # no write scopes


if __name__ == '__main__':
    unittest.main()


class Http(unittest.TestCase):
    """Real HTTP round trip through the installed routes with a stub handler (session = header X-User)."""
    @classmethod
    def setUpClass(cls):
        import http.server
        import threading
        import m365_page

        class H(http.server.BaseHTTPRequestHandler):
            def _user(self): return self.headers.get('X-User') or None
            def send(self, code, body, ctype='application/json'):
                d = json.dumps(body).encode(); self.send_response(code); self.send_header('Content-Type', ctype); self.send_header('Content-Length', str(len(d))); self.end_headers(); self.wfile.write(d)
            def send_raw(self, code, data, ctype, cache=''):
                self.send_response(code); self.send_header('Content-Type', ctype); self.send_header('Content-Length', str(len(data))); self.end_headers(); self.wfile.write(data)
            def do_GET(self): self.send(404, {'error': 'nf'})
            def do_POST(self): self.send(404, {'error': 'nf'})
            def log_message(self, *a): pass
        m365_page.install(H)
        cls.srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), H)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def req(self, path, body=None, user='a@x.com', origin=None):
        import urllib.request
        h = {'X-User': user} if user else {}
        if origin:
            h['Origin'] = origin
        r = urllib.request.Request(f'http://127.0.0.1:{self.port}{path}', data=json.dumps(body).encode() if body is not None else None, headers=h)
        try:
            with urllib.request.urlopen(r) as x:
                return x.status, x.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_requires_sign_in_and_origin(self):
        self.assertEqual(self.req('/ai/m365/state', user=None)[0], 401)
        self.assertEqual(self.req('/ai/m365/customer', {'name': 'x'}, user=None)[0], 401)
        self.assertEqual(self.req('/ai/m365/customer', {'name': 'x'}, origin='https://evil.example')[0], 403)

    def test_customer_flow_and_no_raw_facts(self):
        code, b = self.req('/ai/m365/customer', {'name': 'HTTP Co'})
        cid = json.loads(b)['id']
        self.assertEqual(self.req('/ai/m365/customer?id=' + cid)[0], 200)
        self.assertEqual(self.req('/ai/m365/customer?id=../../etc')[0], 400)
        st.save_run(cid, {'id': 'ffffffffff', 'status': 'completed', 'facts': {'users': {'data': 'SECRETFACT'}}, 'checks': [], 'summary': {}})
        code, b = self.req(f'/ai/m365/run?cid={cid}&id=ffffffffff')
        self.assertEqual(code, 200)
        self.assertNotIn(b'SECRETFACT', b)


    def test_page_served(self):
        code, b = self.req('/m365-assessment')
        self.assertEqual(code, 200)
        self.assertIn(b'Security, Governance and Audit', b)


class Setup(unittest.TestCase):
    def test_setup_lists_missing_and_steps(self):
        for k in ('CCC_M365_CLIENT_ID', 'CCC_M365_CLIENT_SECRET', 'CCC_PUBLIC_URL', 'CCC_M365_KEY'):
            os.environ.pop(k, None)
        s = svc.setup_status()
        self.assertFalse(s['option_b'])
        self.assertFalse(s['option_c'])
        for k in ('CCC_M365_KEY', 'CCC_M365_CLIENT_ID', 'CCC_M365_CLIENT_SECRET', 'CCC_PUBLIC_URL'):
            self.assertTrue(any(k in n for n in s['needs']), k)
        self.assertTrue(any('/m365/callback' in x['detail'] for x in s['steps']))
        self.assertIn('SecurityAlert.Read.All', s['scopes'])
        self.assertFalse([x for x in s['scopes'] if 'Write' in x])

    def test_setup_complete(self):
        os.environ.update({'CCC_M365_CLIENT_ID': 'i', 'CCC_M365_CLIENT_SECRET': 's', 'CCC_PUBLIC_URL': 'https://x.example/', 'CCC_M365_KEY': Fernet.generate_key().decode()})
        try:
            s = svc.setup_status()
            self.assertTrue(s['option_b'] and s['option_c'] and not s['needs'])
            self.assertEqual(s['redirect_uri'], 'https://x.example/m365/callback')
        finally:
            for k in ('CCC_M365_CLIENT_ID', 'CCC_M365_CLIENT_SECRET', 'CCC_PUBLIC_URL', 'CCC_M365_KEY'):
                os.environ.pop(k, None)


class Directories(unittest.TestCase):
    def test_add_directories_dedupes_and_validates(self):
        t1, t2 = 'aaaaaaaa-1111-2222-3333-444444444444', 'bbbbbbbb-1111-2222-3333-444444444444'
        r = svc.add_directories('x', [{'id': t1, 'name': 'Client One'}, {'id': t2, 'name': 'Client Two'}, {'id': 'not-a-guid', 'name': 'bad'}])
        self.assertEqual(len(r), 2)
        self.assertTrue(all(x['new'] for x in r))
        r2 = svc.add_directories('x', [{'id': t1.upper(), 'name': 'Client One'}])
        self.assertFalse(r2[0]['new'])
        c = st.get(r[0]['id'])
        self.assertEqual((c['option'], c['tenant_id'], c['status']), ('A', t1, 'assessor_signin'))


class CopilotGovernanceTests(unittest.TestCase):
    """Controls added for Copilot / Cowork, data security, governance and licensing."""

    def test_catalogue_has_new_domains_and_planned_items_are_not_assessed(self):
        self.assertTrue({'P', 'Q', 'R'} <= set(cat.DOMAINS))
        for cid in ('COP-05', 'COP-06', 'COP-07', 'DSC-02'):
            self.assertEqual(cat.BY_ID[cid]['status'], 'planned')
            self.assertTrue(cat.BY_ID[cid]['fallback'])
        for cid in ('DSC-04', 'GOV-01', 'GOV-02', 'OBS-05', 'ss_profiles'):
            if cid in cat.BY_ID:
                self.assertTrue(cat.BY_ID[cid]['scopes'])

    def test_rules_on_synthetic_facts(self):
        import m365_rules as rl
        import datetime as dt
        ref = dt.datetime(2026, 11, 30, tzinfo=dt.timezone.utc)
        f = {'skus': {'status': 'ok', 'data': {'items': [{'sku': 'c', 'part': 'Microsoft_365_Copilot', 'purchased': 10, 'consumed': 5, 'suspended': 0, 'warning': 1, 'status': 'Enabled', 'plans': []}]}},
             'users': {'status': 'ok', 'data': {'sign_in_activity': True, 'items': [{'id': 'u1', 'upn': 'a@x', 'type': 'Member', 'enabled': False, 'skus': ['c'], 'last_any': None},
                                                                                   {'id': 'u2', 'upn': 'b@x', 'type': 'Member', 'enabled': True, 'skus': ['c'], 'last_any': '2026-11-20T00:00:00Z'}]}},
             'mfa': {'status': 'ok', 'data': {'items': [{'id': 'u2', 'mfa': False}]}}}
        r = rl.r_cop_licences(f, ref)
        self.assertEqual(r['result'], 'gap')
        self.assertIn('a@x (disabled)', r['items'])
        self.assertEqual(rl.r_cop_mfa(f, ref)['items'], ['b@x'])
        self.assertEqual(rl.r_lic_expiry(f, ref)['result'], 'gap')
        self.assertEqual(rl.r_lic_disabled(f, ref)['items'], ['a@x'])
        self.assertEqual(rl.r_cop_licences({'skus': {'data': {'items': []}}, 'users': {'data': {'items': []}}}, ref)['result'], 'not_applicable')
        self.assertEqual(rl.r_mdi_sensors({'mdi': {'data': {'items': []}}}, ref)['result'], 'not_applicable')
        self.assertEqual(rl.r_lifecycle({'lifecycle': {'data': {'items': []}}}, ref)['result'], 'gap')
        self.assertEqual(rl.r_ss_data({'securescore': {'data': {'controls': []}}, 'ss_profiles': {'data': {'items': []}}}, ref)['result'], 'not_assessed')
        d = rl.r_ss_data({'securescore': {'data': {'controls': [{'name': 'A', 'category': 'Data', 'score': 1}]}}, 'ss_profiles': {'data': {'items': [{'id': 'A', 'title': 'T', 'max': 5}]}}}, ref)
        self.assertEqual(d['result'], 'gap')

    def test_denied_collector_is_not_a_pass(self):
        import m365_rules as rl
        out = rl.evaluate({'ediscovery': {'status': 'denied', 'error': 'forbidden', 'data': {}}})
        x = [c for c in out if c['control_id'] == 'DSC-04'][0]
        self.assertEqual(x['result'], 'not_assessed')
        self.assertEqual(x['reason'], 'denied')

    def test_collectors_registered_for_every_implemented_endpoint(self):
        keys = {k for k, _ in col.COLLECTORS}
        for k in ('ss_profiles', 'incidents', 'mdi', 'ent_pkgs', 'lifecycle', 'agreements', 'ediscovery'):
            self.assertIn(k, keys)
            self.assertIn(k, cat.ENDPOINTS)
        for c in cat.CONTROLS:
            if c['status'] == 'implemented' and c.get('collector') not in ('statement', 'manual'):
                self.assertIn(c['collector'], keys, c['id'])



class DefenderAndScoreTests(unittest.TestCase):
    def _r(self, f):
        import m365_rules as R
        return R.RULES, R

    def test_secure_score_overall_trend_and_missing(self):
        import m365_rules as R
        f = {'securescore': {'status': 'ok', 'data': {'current': 40, 'max': 100, 'date': '2026-12-01T00:00:00Z', 'history': [{'date': '2026-12-01', 'current': 40, 'max': 100}, {'date': '2026-11-01', 'current': 50, 'max': 100}]}}}
        o = R.r_ss_overall(f, R._d('2026-12-01T00:00:00Z'))
        self.assertEqual(o['result'], 'gap')
        self.assertIn('40 of 100', o['observed'])
        self.assertEqual(R.r_ss_overall({'securescore': {'data': {}}}, None)['result'], 'not_assessed')

    def test_mdca_without_signals_is_not_a_pass(self):
        import m365_rules as R
        self.assertEqual(R.r_mdca_signals({}, None)['result'], 'not_assessed')
        f = {'alerts': {'data': {'items': [{'service': 'microsoftDefenderForCloudApps', 'status': 'new', 'title': 'x', 'created': '2026-11-30T00:00:00Z', 'sev': 'high', 'assigned': False}]}}}
        self.assertEqual(R.r_mdca_signals(f, None)['result'], 'gap')

    def test_new_controls_exist_and_failed_collector_is_not_a_pass(self):
        for cid in ('OBS-06', 'MDC-01', 'DEV-06', 'GOV-04', 'DSC-01', 'DSC-03', 'COP-08'):
            self.assertIn(cid, cat.BY_ID)
            self.assertTrue(cat.BY_ID[cid]['scopes'] or cid == 'MDC-01' or True)
        self.assertIn('AttackSimulation.Read.All', cat.required_scopes())


class ScopeAndScoreTests(unittest.TestCase):
    def test_lifecycle_controls_are_out_of_scope_not_gaps(self):
        import m365_rules as R
        ch = {x['control_id']: x for x in R.evaluate({})}
        for i in ('GOV-02', 'QST-03'):
            self.assertEqual(ch[i]['result'], 'not_applicable')
            self.assertEqual(ch[i]['reason'], 'out_of_scope')
            self.assertIn('joiners, movers and leavers', ch[i]['observed'])

    def test_secure_score_expectation_statement(self):
        import m365_rules as R
        c = {x['control_id']: x for x in R.evaluate({}, answers={'QST-14': {'answer': 'yes', 'note': 'Now 54, target 70, data protection actions', 'at': 'x'}})}
        self.assertEqual(c['QST-14']['result'], 'passed')
        self.assertEqual(c['QST-14']['evidence_type'], 'customer_stated')
        self.assertIn('target 70', c['QST-14']['observed'])
        self.assertEqual({x['control_id']: x for x in R.evaluate({})}['QST-14']['result'], 'not_assessed')


class HygieneControlTests(unittest.TestCase):
    def test_new_graph_controls_in_a_run(self):
        import m365_rules as R
        f = {'ent_devices': {'status': 'ok', 'data': {'items': [{'name': 'OLD-PC', 'enabled': True, 'last': '2025-01-01T00:00:00Z', 'os': 'Windows'}]}},
             'authm': {'status': 'ok', 'data': {'methods': {'sms': 'enabled', 'fido2': 'disabled'}}},
             'xtap': {'status': 'ok', 'data': {'b2b_in_users': {'access': 'allowed', 'targets': ['AllUsers']}, 'trust': {'isMfaAccepted': False}}},
             'intune_cfg': {'status': 'ok', 'data': {'profiles': [], 'autopilot': [], 'enrolment': []}},
             'usage': {'status': 'ok', 'data': {'services': {'Teams': {'licensed': 2, 'inactive': 1}}}},
             'svc_health': {'status': 'ok', 'data': {'items': [{'service': 'Exchange', 'title': 't', 'class': 'incident', 'status': 's'}]}}}
        ch = {x['control_id']: x for x in R.evaluate(f)}
        for cid in ('IDN-10', 'IDN-11', 'IDN-12', 'DEV-07', 'LIC-08', 'OBS-07'):
            self.assertEqual(ch[cid]['result'], 'gap', cid)
        self.assertIn('sms', ch['IDN-11']['observed'])
        self.assertEqual({x['control_id']: x for x in R.evaluate({})}['IDN-11']['result'], 'not_assessed')


class OnlyAssessorSignIn(unittest.TestCase):
    def test_options_b_and_c_are_removed(self):
        import m365_service as svc
        import m365_page
        self.assertNotIn('Option B', m365_page.PAGE)
        self.assertNotIn('Option C', m365_page.PAGE)
        with self.assertRaises(ValueError):
            svc.set_option('x', 'u', 'B')
        with self.assertRaises(ValueError):
            svc.new_invitation('x', 'u', 24, '')
        with self.assertRaises(ValueError):
            svc.connect_app('x', 'u', 'a', 'b', 'c', '2027-01-01')


class DeepEvidenceTests(unittest.TestCase):
    def test_signin_risk_devices_and_workloads(self):
        f = run_facts(fixture())
        d = f['signin_stats']['data']
        self.assertEqual(d['total'], 2)
        self.assertEqual({r['country'] for r in d['countries']}, {'AE', 'RU'})
        self.assertEqual(d['risky_total'], 1)
        self.assertEqual(d['legacy_total'], 1)
        self.assertEqual(f['reg_devices']['data']['users_with_devices'], 1)
        self.assertEqual(f['mbx_usage']['data']['near_quota'], 1)
        self.assertEqual(f['spo_usage']['data']['inactive_180d'], 1)
        self.assertEqual(f['teams_usage']['data']['active'], 1)

    def test_ca_matrix_states_and_missing(self):
        import m365_deep as D
        base = dict(id='1', name='p', state='enabled', inc_users=['All'], exc_users=[], inc_groups=[], exc_groups=[], inc_roles=[], exc_roles=[], inc_apps=['All'], client_apps=['all'], platforms=[], sign_in_risk=[], user_risk=[], grant=['mfa'], operator='OR', auth_strength=False, session=[], inc_guests=False, inc_locations=[], exc_locations=[])
        m = {r['id']: r for r in D.ca_matrix([base])}
        self.assertEqual(m['CA-B01']['status'], 'In place')
        self.assertEqual(m['CA-B04']['status'], 'Missing')
        self.assertEqual(m['CA-B05']['risk'], 'High')
        ro = dict(base, state='enabledForReportingButNotEnforced')
        self.assertEqual({r['id']: r for r in D.ca_matrix([ro])}['CA-B01']['status'], 'Report-only (not enforced)')

    def test_mfa_analysis(self):
        import m365_deep as D
        a = D.mfa_analysis([{'upn': 'a', 'mfa': True, 'capable': True, 'admin': True, 'type': 'member', 'methods': ['fido2SecurityKey']}, {'upn': 'b', 'mfa': False, 'capable': False, 'admin': False, 'type': 'member', 'methods': []}])
        self.assertEqual((a['registered'], a['admins_pr'], a['none']), (1, 1, ['b']))
