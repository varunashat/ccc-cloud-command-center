FROM cccacr1a5492.azurecr.io/ccc@sha256:a8c0259f1b3e46cf49aea9aab5f8d249e6e0623018b5de03e13f170440214764
# Enable the approved chat pilot in the hosted image; runtime 0 disables it.
ENV CCC_CHAT_TASKS_ENABLED=1
RUN (command -v ffmpeg >/dev/null || (apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*)) || echo "ffmpeg install skipped"
RUN pip install --no-cache-dir "reportlab>=4,<6" "python-pptx>=1.0,<2" "python-docx>=1.1,<2" "azure-ai-projects>=2.8.0" "azure-identity>=1.19,<2" "azure-storage-blob>=12.19,<13" "imageio-ffmpeg>=0.5" "pillow>=10" "pillow-heif>=0.18" "pypdf>=4" "openpyxl>=3.1,<4"
COPY server_app.py supervisor.js hub_jobs.py hub_worker.py hub_workspace.js hub_chat.py hub_chat_task.py hub_report.py deploy_chat.py browser_agent.py laptop_agent.py agent_store.py attachments.py weather_page.py dashboard.html ai_assist.py tam_proxy.py partner_azure.py partner_azure_page.py boq_compliance.py boq_report.py pwa.py ui_enterprise.py foundry_studio.py foundry_studio_page.py waf_engine.py waf_assessment.py waf_arch.py waf_charts.py waf_cost.py waf_costreport.py waf_deck.py waf_inventory.py waf_migrate.py waf_nva.py waf_invreport.py rag_agent.py waf_insights.py waf_pricing.py waf_proposal.py waf_report_ext.py foundry_models.py sow_xml_helpers.py m365_catalog.py m365_graph.py m365_collect.py m365_rules.py m365_store.py m365_service.py m365_page.py m365_report.py m365_report_deep.py m365_deep.py m365_meta.py waf_page.py waf_topology.py waf_deep.py waf_entra.py boq_compliance_page.py azure_catalog.py azure_catalog_page.py social_ig.py social_ig_page.py mcp_client.py memory_store.py docintel.py linkedin.py linkedin_page.py /app/

COPY app.py calculator_direct.py incremental_cloud.py /app/
COPY discovery/azure_discovery.py discovery/service_catalog.py /app/discovery/
COPY assets/ /app/assets/
COPY estimator/azure_estimator.py /app/estimator/
COPY laptop/__init__.py laptop/policy.py /app/laptop/
COPY proposal/noventiq_ppt.py /app/proposal/
COPY proposal/noventiq_ppt_assets/ /app/proposal/noventiq_ppt_assets/
COPY pwa/ /app/pwa/
COPY ui/ /app/ui/
