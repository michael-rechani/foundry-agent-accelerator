# Agent add-ons

[Home](../README.md) / Add-ons

Add-ons are optional tools for agents. The manifests here describe their Lab
catalog cards and provide draft deployment and acceptance material. Listing a
tool in the catalog doesn't enable it or deploy Azure resources.

Writing an add-on? See the [add-on package format](../docs/addon-package-format.md)
for the manifest, plan checks, and approval boundaries.

| Package | What's here |
| --- | --- |
| [Code interpreter](code-interpreter/DEPLOY.md) | Draft runbook and acceptance case for the built-in Foundry tool. Off by default. |
| [Knowledge search](knowledge-search/DEPLOY.md) | Draft package, Terraform and acceptance case for using Azure AI Search. See the [retrieval guide](../docs/knowledge-retrieval.md) for the separate Lab retrieval path. |

Run the package and generated catalog checks from the repository root. Neither
command contacts Azure:

```powershell
python addons/check_addons.py
python addons/build_catalog.py
```
