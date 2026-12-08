import { useEffect, useId } from "react";
import { Button, Dialog, DialogBody, DialogFooter, DialogHeader, IconButton } from "@material-tailwind/react";
import { BuildingOffice2Icon, ExclamationCircleIcon, XMarkIcon } from "@heroicons/react/24/outline";
import FormSaveButton from "@/components/buttons/FormSaveButton";
import Checkbox from "@/components/inputs/Checkbox";
import { PasswordInput, SearchInput, SelectInput, TextInput } from "@/components/inputs";
import { Error } from "@/components/Error";
import { useEnrollmentContext } from "@/contexts/EnrollmentContext";
import useBackdropDismiss from "@/hooks/backdropDismiss";
import { SCHOOL_MODULES } from "@/configs/moduleGates";
import { confirmAction } from "@/components/ConfirmDialog";
import { getCanteenAccess } from "@/services/functions/canteen";
import { rupees } from "@/services/functions/licensing";

// One titled block of the form. `!items-start`: a field with a message under it
// must not push its neighbours' inputs a line up (`.mygrid` bottom-aligns).
function Group({ title, children }) {
    const headingId = useId();
    return (
        <div role="group" aria-labelledby={headingId} className="min-w-0">
            <p id={headingId} className="app-dialog-group">{title}</p>
            <div className="mygrid !items-start !gap-x-5 !gap-y-4">
                {children}
            </div>
        </div>
    );
}

// Every switch shares one shape: tick → onChange, leave → onBlur.
// `confirmOff`, when given, is asked before a tick is taken off; answering
// no leaves the facility on.
function Flag({ name, text, description = null, admin, methods, confirmOff = null, disabled = false, checked }) {
    return (
        <div className="app-dialog-flag sm:col-span-6">
            <Checkbox name={name} checked={checked ?? admin?.[name]} text={text} description={description} disabled={disabled} onClick={async () => {
                if (disabled) return;
                const next = !admin?.[name];
                if (!next && confirmOff && !(await confirmOff())) return;
                methods.onChange({ name, value: next });
            }} onBlur={() => {
                methods.onBlur({ name, value: !admin?.[name] });
            }} />
        </div>
    );
}

/**
 * Add a school, or edit one — the same form, over the list.
 *
 * Opened by "Add school" above the table and by a row's Edit. Closed by
 * Close, Cancel, a click on the backdrop, and Escape — but Escape belongs to
 * an open picker first. Left to the dialog, one press closed the Economic
 * Year list AND the form under it, with everything typed.
 */
function SchoolFormDialog() {
    const { data: { admin, economicYears, formOpen, formError, licence, plans = [] }, errors, methods, status } = useEnrollmentContext();
    const titleId = useId();
    const aboutId = useId();
    const isEdit = !!admin?.id;
    // A new school on a plan has that plan's facilities and its last day as the
    // renew date. A school on a subscription is changed under Subscriptions:
    // here its facilities and renew date are shown, not edited.
    const plan = !isEdit && licence?.plan !== "custom" ? plans.find((p) => String(p.id) === String(licence?.plan)) : null;
    const managed = isEdit && !!admin?.managed;
    const fromPlan = plan ? new Set(plan.modules.map((code) => `uses_${code}`)) : null;
    const setLicence = ({ name, value }) => methods.onLicenceChange?.({ name, value });

    // The facilities are switched here and only here. Switching the canteen
    // off strands the money families have topped up onto cards, so the school
    // is told how much before it goes off, as the old Canteen Access page did.
    async function confirmCanteenOff() {
        let held = 0;
        try {
            const { schools } = await getCanteenAccess();
            held = Number((schools || []).find((x) => String(x.id) === String(admin?.id))?.held || 0);
        } catch { /* the warning still goes out, without the figure */ }
        return confirmAction({
            tone: "warning",
            confirmText: "Switch off",
            title: `Switch the canteen OFF for ${admin?.name || "this school"}?`,
            body: "The school stops seeing the Canteen menu, and every canteen page stops answering for them when you save. "
                + "Nothing is deleted: items, sales and card accounts come back if it is switched on again."
                + (held > 0 ? ` Rs. ${held.toLocaleString("en-IN")} of families' top-ups is still held on cards and cannot be refunded through the canteen while it is off.` : ""),
        });
    }
    const { panelRef, outsidePress } = useBackdropDismiss();

    useEffect(() => {
        if (!formOpen) return;
        const onKeyDown = (e) => {
            if (e.key !== 'Escape' || document.querySelector('.app-picker')) return;
            methods.closeForm();
        };
        document.addEventListener('keydown', onKeyDown);
        return () => document.removeEventListener('keydown', onKeyDown);
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [formOpen]);

    return (
        <Dialog ref={panelRef} open={!!formOpen} handler={methods.closeForm} size="lg" dismiss={{ outsidePress, escapeKey: false }}
            aria-labelledby={titleId} className="app-dialog app-dialog-wide">
                <form onSubmit={methods.onSubmit} className="flex min-h-0 flex-1 flex-col">
                    <DialogHeader className="app-dialog-head">
                        <span className="app-dialog-chip" aria-hidden="true">
                            <BuildingOffice2Icon className="h-5 w-5" />
                        </span>
                        <span className="min-w-0 flex-1 flex flex-col">
                            <span id={titleId} className="app-dialog-title truncate">
                                {isEdit ? "Edit school" : "Add school"}
                            </span>
                            <span className="app-dialog-sub truncate">
                                {isEdit
                                    ? `${admin?.name || "School"} · School ID ${admin.id}`
                                    : "Registers the school and the account its admin signs in with."}
                            </span>
                        </span>
                        <IconButton variant="text" size="sm" aria-label="Close" className="shrink-0 rounded-full"
                            onClick={methods.closeForm}>
                            <XMarkIcon className="h-5 w-5" />
                        </IconButton>
                    </DialogHeader>

                    <DialogBody className="app-dialog-body flex flex-col gap-y-5">
                        <Group title="School">
                            <TextInput grid={8} value={admin?.name} input={{ name: 'name', label: 'Organization Name', required: true }} {...methods} error={errors?.name} />
                            <TextInput value={admin?.pan_no} input={{ name: 'pan_no', label: 'PAN No.', required: true }} {...methods} error={errors?.pan_no} />
                            <TextInput grid={8} value={admin?.address} input={{ name: 'address', label: 'Address', required: true }} {...methods} error={errors?.address} />
                            <TextInput value={admin?.estd_date} input={{ name: 'estd_date', label: 'ESTD Date. (BS)', required: true }} {...methods} error={errors?.estd_date} />
                            <TextInput grid={12} value={admin?.slogan} input={{ name: 'slogan', label: 'Slogan' }} {...methods} error={errors?.slogan} />
                            <div className="sm:col-span-12">
                                <label htmlFor={aboutId} className="app-field-label text-sm font-medium leading-6 text-gray-900">
                                    About us
                                </label>
                                <textarea id={aboutId} name="about_us" rows={2} value={admin?.about_us ?? ''}
                                    aria-invalid={errors?.about_us ? true : undefined}
                                    className="app-field-shell app-dialog-textarea mt-1 block w-full border border-blue-gray-200 shadow-sm"
                                    onChange={(e) => {
                                        const { name, value } = e.target;
                                        methods.onChange({ name, value });
                                    }} onBlur={(e) => {
                                        const { name, value } = e.target;
                                        methods.onBlur({ name, value });
                                    }} />
                                <Error error={errors?.about_us} />
                            </div>
                        </Group>

                        <Group title="Contact">
                            <TextInput value={admin?.contact} input={{ name: 'contact', label: 'Contact' }} {...methods} error={errors?.contact} />
                            <TextInput value={admin?.telephone} input={{ name: 'telephone', label: 'Telephone' }} {...methods} error={errors?.telephone} />
                            <TextInput value={admin?.email} input={{ name: 'email', label: 'Email', type: 'email', required: true }} {...methods} error={errors?.email} />
                        </Group>

                        <Group title="Licence">
                            <SearchInput input={{ name: 'economic_year', label: "Economic Year", options: economicYears, required: true }} value={admin?.economic_year} {...methods} error={errors?.economic_year} />
                            {!isEdit && <>
                                <SelectInput value={licence?.plan} onChange={setLicence}
                                    input={{ name: 'plan', label: 'Plan', options: [
                                        { value: 'custom', name: 'None: the facilities ticked' },
                                        ...plans.map((p) => ({ value: String(p.id), name: p.name })),
                                    ] }} />
                                {plan && <>
                                    <SelectInput value={licence?.kind} onChange={setLicence}
                                        input={{ name: 'kind', label: 'Starts with', options: [
                                            { value: 'paid', name: 'A paid term' },
                                            { value: 'trial', name: 'A free trial' },
                                        ] }} />
                                    {licence?.kind === 'trial'
                                        ? <TextInput value={licence?.trial_days} onChange={setLicence}
                                            input={{ name: 'trial_days', label: 'Trial length (days)', type: 'number', placeholder: String(plan.trial_days || 14) }} />
                                        : <SelectInput value={licence?.months} onChange={setLicence}
                                            input={{ name: 'months', label: 'Term', options: Object.keys(plan.prices).sort((a, b) => a - b).map((months) => ({
                                                value: months, name: `${months === '12' ? '1 year' : `${months} month${months === '1' ? '' : 's'}`} · ${rupees(plan.prices[months])}`,
                                            })) }} />}
                                </>}
                                <TextInput value={licence?.starts_on} onChange={setLicence}
                                    input={{ name: 'starts_on', label: 'Starts on (BS)', placeholder: 'Today' }} />
                            </>}
                            {plan
                                ? <TextInput value="" input={{ name: 'renew_date', label: 'Renew Date', readOnly: true, placeholder: 'The last day of the plan' }} onChange={() => null}
                                    info="Set from the plan's term or trial when the school is saved." />
                                : <TextInput value={admin?.renew_date} input={{ name: 'renew_date', label: 'Renew Date', required: !managed, readOnly: managed }} {...methods}
                                    error={errors?.renew_date}
                                    info={managed ? `${admin?.plan_name || 'Subscription'}: change it under Subscriptions.` : undefined} />}
                        </Group>

                        <Group title="Admin sign-in">
                            <TextInput value={admin?.username || admin?.account__username} input={{ name: 'username', label: 'Username', required: true }} {...methods} error={errors?.username} />
                            {!isEdit && (
                                <PasswordInput value={admin?.password} input={{ name: 'password', label: 'Password', required: true }} {...methods} error={errors?.password} />
                            )}
                        </Group>

                        {/* What the school gets. A facility left unticked is
                            off the school's menus and refused by the server;
                            switching one off later deletes nothing in it. */}
                        <Group title={plan ? `Facilities in ${plan.name}` : managed ? "Facilities, from its subscription" : "Facilities"}>
                            {SCHOOL_MODULES.map(({ flag, label, hint }) => (
                                <Flag key={flag} name={flag} text={label} description={hint} admin={admin} methods={methods}
                                    disabled={!!plan || managed} checked={fromPlan ? fromPlan.has(flag) : undefined}
                                    confirmOff={flag === 'uses_canteen' && isEdit ? confirmCanteenOff : null} />
                            ))}
                        </Group>

                        <Group title="Options">
                            <Flag name="uses_sms" text="Uses SMS?" admin={admin} methods={methods} />
                            <Flag name="test_account" text="Is this a testing school profile?" admin={admin} methods={methods} />
                            <Flag name="time_set_required" text="Time set required? (attendance in/out cutoff)" admin={admin} methods={methods} />
                        </Group>
                    </DialogBody>

                    <DialogFooter className="app-dialog-foot">
                        {formError &&
                            <p role="alert" className="app-dialog-error">
                                <ExclamationCircleIcon className="h-4 w-4 shrink-0" aria-hidden="true" />
                                <span>{formError}</span>
                            </p>}
                        <div className="app-actions app-dialog-actions">
                            <Button variant="text" type="button" onClick={methods.closeForm}>Cancel</Button>
                            <Button variant="outlined" type="button" onClick={methods.resetFormFields}>Reset</Button>
                            <FormSaveButton saving={status?.uploading} isUpdate={isEdit} />
                        </div>
                    </DialogFooter>
                </form>
        </Dialog>
    );
}

export default SchoolFormDialog;
