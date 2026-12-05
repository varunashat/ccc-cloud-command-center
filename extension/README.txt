CCC Edge/Chrome extension v2.1.0

What's new: the Environment & Deployment page in Cloud Command Center can now drive YOUR signed-in Azure portal tab
from a chat. Azure AI Foundry (the CCC app's own resource) decides each step; this extension clicks/types in the tab.

Install / update
1. Edge: edge://extensions  (Chrome: chrome://extensions) -> turn on Developer mode.
2. Remove the old CCC extension, then "Load unpacked" and pick this folder.
3. Reload the Cloud Command Center tab.

Safety built in
- After updating files, click Reload on the extension in chrome://extensions.
- Acts only on ONE tab it opened, on public https websites (Azure portal, GitHub, Google, shops...). Never on local or private addresses.
- Anything that spends money or sends something (place order, pay, send, post) is held until you approve it on the Cloud Command Center page.
- Never types into password fields or fields labelled password/secret/key/token/card; it asks you instead.
- You enter passwords and MFA yourself. Press Stop on the page at any time. 250-step cap per task.


Version 2.3.0 (what is new)
- Waits for a page to finish loading before it reads it and after each click, so it stops acting on half-loaded pages.
- Follows links that open in a new tab or popup instead of staying on the old page.
- Reads buttons and fields inside web components (open shadow DOM), which many shop sites use.
- Reports how far down the page it is (scroll position) so it knows when to scroll.
- Several tabs at once (one lane per store), a way to bring a stuck lane's tab to the front, and an orange outline on what it clicks or types into.
Install: open the extensions page, switch on Developer mode, press Load unpacked and pick the extension folder (replace the old one), then reload the Cloud Command Center page.
