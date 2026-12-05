/**
 * @NApiVersion 2.1
 * @NScriptType UserEventScript
 * @NModuleScope SameAccount
 *
 * Script ID   : customscript_xcust_ue_so_approve
 * File        : xcust_ue_so_approve.js
 * Work ID     : REQ-012, ISSUE-021
 * Customer    : ACME
 * Author      : DAN (Dan)
 * Description : Two-level approval on Sales Order
 *
 * Revision History
 * Date       | Author | Work ID | Change
 * 2026-12-04 | DAN | REQ-012 | Initial version
 * 2026-12-20 | DAN | ISSUE-021 | Fix approver lookup when the department is empty
 */
define(['N/log', './lib/xcust_lib_so_approve'], (log, approve) => {
    const beforeSubmit = (scriptContext) => {
        try {
            approve.apply(scriptContext.newRecord, scriptContext.type);
        } catch (e) {
            log.error({ title: 'xcust_ue_so_approve.beforeSubmit', details: e });
            throw e;
        }
    };

    return { beforeSubmit };
});
