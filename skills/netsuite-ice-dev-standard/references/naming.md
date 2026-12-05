# Naming

All names come from `nsdev.py name script` or `nsdev.py name object`. The tool applies
these rules and the SDF length limits. Write IDs by hand only to discuss them.

## 1. Prefix `<p>`

| Prefix | Use for |
|---|---|
| `ice` | iCE products and reusable iCE assets: iCE Tax, iCE Lease, bundles, shared libraries that ship to more than one customer |
| `xcust` | customization built for one customer |

One work item uses one prefix. A customer-specific change to an iCE product file keeps the
file's existing name (it is an existing file) and any NEW object added for that customer
only is `xcust`. A project can fix its default in `_claude/DECISIONS-TECH.md` section 3:

```
- naming-prefix: xcust
```

## 2. Scripts and deployments

```
Script ID      customscript_<p>_<type>_<module>_<func>
Deployment ID  customdeploy_<p>_<type>_<module>_<func>            one deployment
               customdeploy_<p>_<type>_<module>_<func>_<suffix>   several deployments
```

- `<type>` from section 3, `<module>` from section 4.
- `<func>`: short function name, lowercase words joined by `_`, for example `approve`,
  `wht_cert`, `sync_item`. Say what it does, not which ticket asked for it.
- Limit 40 characters for the whole ID, script and deployment alike. With `xcust`, a
  2-letter type and a 2-letter module, `<func>` has 15 characters; a deployment suffix
  takes its length plus 1 out of that. Decide the suffixes before fixing `<func>`.

Deployment suffix (1 to 6 characters, a-z 0-9):

| Situation | Suffix | Example |
|---|---|---|
| One deployment | none | `customdeploy_xcust_sl_ap_payrun` |
| Record-bound script (ue, cs, wa, mu) deployed on several record types | record abbreviation: `so` `inv` `vb` `po` `je` `cust` `vend` `item`, or the project's own | `customdeploy_xcust_ue_so_appr_so`, `..._inv` |
| Scheduled or Map/Reduce with several schedules or purposes | purpose: `d` daily, `w` weekly, `m` monthly, `adhoc` | `customdeploy_ice_mr_tax_wht_cert_m` |
| Anything else | two digits `02`, `03` (the first keeps no suffix) | `customdeploy_xcust_rl_int_order_02` |

When a script is designed for several record types from the start, give every deployment
a record suffix, including the first.

## 3. Type codes (fixed list)

| Code | Script type | @NScriptType | SDF object | User sees it on screen |
|---|---|---|---|---|
| `ue` | User Event Script | `UserEventScript` | `<usereventscript>` | no |
| `cs` | Client Script | `ClientScript` | `<clientscript>` | yes |
| `sl` | Suitelet | `Suitelet` | `<suitelet>` | yes |
| `mr` | Map/Reduce Script | `MapReduceScript` | `<mapreducescript>` | no |
| `ss` | Scheduled Script | `ScheduledScript` | `<scheduledscript>` | no |
| `rl` | RESTlet | `Restlet` | `<restlet>` | no |
| `wa` | Workflow Action Script | `WorkflowActionScript` | `<workflowactionscript>` | no |
| `pl` | Portlet Script | `Portlet` | `<portlet>` | yes |
| `mu` | Mass Update Script | `MassUpdateScript` | `<massupdatescript>` | no |
| `bi` | Bundle Installation Script | `BundleInstallationScript` | `<bundleinstallationscript>` | no |
| `si` | SDF Installation Script | `SDFInstallationScript` | `<sdfinstallationscript>` | no |
| `ca` | Custom Record Action Script | `CustomRecordActionScript` | `<customrecordactionscript>` | no |
| `gl` | Custom GL Lines Plug-in | - | `<customglplugin>` | no |
| `pt` | Custom Plug-in Type | - | `<plugintype>` | no |
| `pi` | Custom Plug-in Implementation | `plugintypeimpl` | `<pluginimplementation>` | no |
| `ec` | Email Capture Plug-in | - | `<emailcaptureplugin>` | no |
| `bp` | Bank Statement Parser Plug-in | - | `<bankstatementparserplugin>` | no |
| `px` | Other plug-in type (name the type in the header) | - | - | no |
| `lib` | Library module (no script record) | - | - | no |

"User sees it on screen = yes" means the Sandbox evidence needs screenshots. A User Event
that adds a button or changes a form, and any printed PDF or template, is also UI-facing:
set `ui_facing` on those cases.

A script type that is not in the list (for example SPA, SSP application, CustomTool): stop
and ask the TC. Do not invent a code.

## 4. Module codes (fixed list, extendable per project)

| Code | Meaning |
|---|---|
| `gl` | General Ledger |
| `ap` | Accounts Payable |
| `ar` | Accounts Receivable |
| `po` | Purchasing |
| `so` | Sales and Order to Cash |
| `inv` | Inventory |
| `fa` | Fixed Assets |
| `tax` | Tax (VAT) |
| `wht` | Withholding Tax |
| `cm` | Cash Management |
| `bud` | Budget |
| `lease` | Lease |
| `mfg` | Manufacturing and Production |
| `int` | Integration |
| `rpt` | Report |
| `com` | Common and shared library |
| `admin` | Administration and setup |

Pick from this list plus the project's additions. If nothing fits, ask. A project adds a
code in `_claude/DECISIONS-TECH.md` section 3 (owner TC or DEV), 2 to 6 characters:

```
- module-code: hr = Human Resources [ยืนยัน] [TEE 2026-12-01]
```

`nsdev.py` reads these lines when run with `--project` or inside the project folder.

## 5. Files and folders

```
SuiteScripts/<p>_<module>_<feature>/<p>_<type>_<module>_<func>.js          entry point
SuiteScripts/<p>_<module>_<feature>/lib/<p>_lib_<module>_<name>.js         library of the feature
SuiteScripts/<p>_com_<name>/lib/<p>_lib_com_<name>.js                      library shared by features
__tests__/<p>_<type>_<module>_<func>.test.js                               test of the entry point
__tests__/<p>_lib_<module>_<name>.test.js                                  test of the library
Objects/<script id>.xml                                                    SDF object, file name = script ID
```

- File name = script ID without `customscript_`. One script record, one file.
- `<feature>` groups the scripts of one solution; default is `<func>`.
- Lowercase, no spaces, `.js`. A client module that a Suitelet attaches with
  `clientScriptModulePath` has no script record; name it `<p>_cs_<module>_<func>.js` anyway.
- In a SuiteApp project the root is `SuiteApps/<application id>/` instead of `SuiteScripts/`.
- NEW files only. Never rename or move an existing file: the script record, the object XML
  (`scriptfile`), `define` paths of other files and bundles point at the old path.

## 6. Other objects

`<p>` = `ice` or `xcust`. "Limit" is the maximum length of the whole ID. "Room" is what is
left after the SDF prefix and `_xcust_` (two more with `ice`).

| Kind (`--kind`) | Pattern | Limit | Room | Object | SDF type |
|---|---|---|---|---|---|
| `script` | `customscript_<p>_<type>_<module>_<func>` | 40 | 21 | Script record (all script and plug-in types) | all script and plug-in record types |
| `deploy` | `customdeploy_<p>_<type>_<module>_<func>` | 40 | 21 | Script deployment | scriptdeployment |
| `param` | `custscript_<p>_<scriptabbr>_<name>` | 40 | 23 | Script parameter | scriptcustomfield |
| `custbody` | `custbody_<p>_<name>` | 38 | 23 | Transaction body field | transactionbodycustomfield |
| `custcol` | `custcol_<p>_<name>` | 37 | 23 | Transaction column field and item option | transactioncolumncustomfield, itemoptioncustomfield |
| `custentity` | `custentity_<p>_<name>` | 40 | 23 | Entity field | entitycustomfield |
| `custitem` | `custitem_<p>_<name>` | 38 | 23 | Item field | itemcustomfield |
| `custevent` | `custevent_<p>_<name>` | 39 | 23 | CRM field | crmcustomfield |
| `custitemnumber` | `custitemnumber_<p>_<name>` | 44 | 23 | Item number field | itemnumbercustomfield |
| `customrecord` | `customrecord_<p>_<module>_<name>` | 40 | 21 | Custom record type | customrecordtype |
| `custrecord` | `custrecord_<p>_<recabbr>_<name>` | 40 | 23 | Custom record field and other custom field | customrecordcustomfield, othercustomfield |
| `customlist` | `customlist_<p>_<name>` | 38 | 21 | Custom list | customlist |
| `customsearch` | `customsearch_<p>_<module>_<name>` | 40 | 21 | Saved search | savedsearch |
| `customworkflow` | `customworkflow_<p>_<module>_<name>` | 40 | 19 | Workflow | workflow |
| `custworkflow` | `custworkflow_<p>_<name>` | 42 | 23 | Workflow field | workflowcustomfield |
| `custwfstate` | `custwfstate_<p>_<name>` | 41 | 23 | Workflow state field | workflowstatecustomfield |
| `customrole` | `customrole_<p>_<name>` | 40 | 23 | Role | role |
| `custform` | `custform_<p>_<rectype>_<name>` | 99 | 84 | Entry, transaction and address form | entryForm, transactionForm, addressForm |
| `custtmpl` | `custtmpl_<p>_<module>_<name>` | 98 | 83 | Advanced PDF/HTML template | advancedpdftemplate |
| `custemailtmpl` | `custemailtmpl_<p>_<module>_<name>` | 99 | 79 | Email template | emailtemplate |
| `customtransaction` | `customtransaction_<p>_<name>` | 40 | 16 | Custom transaction type | customtransactiontype |
| `cseg` | `cseg_<p>_<name>` | 19 | 8 | Custom segment | customsegment |
| `custtab` | `custtab_<p>_<name>` | 40 | 26 | Subtab | subtab |
| `custsublist` | `custsublist_<p>_<name>` | 40 | 22 | Sublist | sublist |
| `custimport` | `custimport_<p>_<module>_<name>` | 40 | 23 | Saved CSV import | savedcsvimport |
| `custcollection` | `custcollection_<p>_<module>_<name>` | 60 | 39 | Translation collection | translationcollection |
| `custcenter` | `custcenter_<p>_<name>` | 99 | 82 | Center | center |
| `custcentertab` | `custcentertab_<p>_<name>` | 99 | 79 | Center tab | centertab |
| `custcentercategory` | `custcentercategory_<p>_<name>` | 99 | 74 | Center category | centercategory |
| `custlink` | `custlink_<p>_<name>` | 48 | 33 | Center link | centerlink |
| `custdataset` | `custdataset_<p>_<module>_<name>` | 99 | 81 | Workbook dataset | dataset |
| `custworkbook` | `custworkbook_<p>_<module>_<name>` | 99 | 80 | Workbook | workbook |

- `<recabbr>`: 2 to 5 letters for the custom record the field belongs to, the same for all
  its fields (`customrecord_xcust_so_appr_rule` -> `apr` -> `custrecord_xcust_apr_limit`).
  For an "other custom field" on a standard record use the record's abbreviation (`acc`,
  `dept`, `loc`, `sub`).
- `<scriptabbr>`: type and function squeezed, the same for all parameters of one script
  (`customscript_xcust_ue_so_approve` -> `uesoappr` -> `custscript_xcust_uesoappr_limit`).
- `<rectype>`: the NetSuite record type the form belongs to (`salesorder`, `vendorbill`).
- Custom list values, custom record instances, workflow states, actions and transitions
  keep the IDs NetSuite generates. When code must refer to one, give it a readable
  lowercase ID within 40 characters and record it in `DECISIONS-TECH.md`.
- Custom segment: only 19 characters in total, so `cseg_xcust_` leaves 8.
- Labels (the Name the user sees) are not IDs: write them for the user, in the language
  the customer uses, without the prefix. Internal objects that users should recognise as
  iCE's may start with "iCE".

## 7. Where the limits come from

SuiteCloud CLI for Java 2025.2.1, file `sdf_metadata/sdf_metadata.xml` inside
`~/.suitecloud-sdk/cli/cli-2025.2.1.jar`: each object type declares
`<attribute name="scriptid" length="N" default="<prefix>"/>`. The numbers above are those
`length` values, read on 2026-12-04. They count the whole ID including the prefix (field
types are prefix + 30: `custcol` 7 + 30 = 37, `custbody` 8 + 30 = 38, `custentity`
10 + 30 = 40). Two notes:

- `customtransactiontype` has a length (40) but no default prefix in that file; the prefix
  `customtransaction` comes from `record_mapping.xml` in the same jar.
- `sublist` is `custsublist` in `sdf_metadata.xml` and `customsublist` in
  `record_mapping.xml`; this standard follows `sdf_metadata.xml`.

When a new CLI version is installed, re-read the file and update `KINDS` in
`scripts/nsdev.py` and the table in section 6; the test suite checks that the two agree.

## 8. Existing names (legacy) and migration

Survey of the current estate (1,395 script object files): the dominant pattern is
`customscript_ice_<type>_<function>` (type second, no module); one customer estate uses `xcust` (467
scripts); file names are mostly `<Feature Name> - UE.js`; headers carry Author and
Revision History but no work ID.

- Existing script IDs, deployment IDs, object IDs, file names and folders stay exactly as
  they are. `check` and `name check` report them as `LEGACY`, never as errors.
- The standard applies to what is created from now on: a new script in an old feature
  folder gets a standard file name and ID; the folder keeps its name.
- A legacy file that is touched gets the header and the 2.1 upgrade, not a new name.
- An ID over the SDF limit is always an error, old or new: SDF cannot deploy it.

## 9. Examples

| Need | Command | Result |
|---|---|---|
| UE on Sales Order, customer work | `name script --prefix xcust --type ue --module so --func approve` | `customscript_xcust_ue_so_approve`, `SuiteScripts/xcust_so_approve/xcust_ue_so_approve.js` |
| Same UE on SO and Invoice | add `--deploy-suffix so --deploy-suffix inv` | `customdeploy_xcust_ue_so_approve_so`, `..._inv` |
| iCE Tax Map/Reduce | `name script --prefix ice --type mr --module wht --func cert_gen --feature cert` | `customscript_ice_mr_wht_cert_gen`, `SuiteScripts/ice_wht_cert/ice_mr_wht_cert_gen.js` |
| Library | `name script --prefix ice --type lib --module wht --func calc --feature cert` | `SuiteScripts/ice_wht_cert/lib/ice_lib_wht_calc.js` |
| Body field | `name object --kind custbody --prefix xcust --name appr_level` | `custbody_xcust_appr_level` |
| Custom record | `name object --kind customrecord --prefix xcust --module so --name appr_rule` | `customrecord_xcust_so_appr_rule` |
| Its field | `name object --kind custrecord --prefix xcust --abbr apr --name limit` | `custrecord_xcust_apr_limit` |
| Script parameter | `name object --kind param --prefix xcust --abbr uesoappr --name limit` | `custscript_xcust_uesoappr_limit` |
| Saved search | `name object --kind customsearch --prefix xcust --module so --name pending_appr` | `customsearch_xcust_so_pending_appr` |
| Form | `name object --kind custform --prefix xcust --rectype salesorder --name std` | `custform_xcust_salesorder_std` |
