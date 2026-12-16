# Staff guide: Education Abroad Portal

For Education Abroad and Risk Management staff. No technical knowledge is needed except where a step
says "ask IT".

| Who | What you can do |
|---|---|
| EA Admin | Programs, questionnaires, application status, fees and payments |
| Risk Officer | Check insurance certificates, close risk flags, view balances |
| Advisor | See assigned students and send a recommendation |

IT creates staff accounts and assigns roles.

## 1. Set up a new program (EA Admin)

1. Open **Programs and forms**, then **Programs**, then **Add program**.
2. Enter a code that is not in use, the name, country, type, and dates.
3. Enter the fee **in cents**. For $1,250.00, type `125000`.
4. Keep **Active** ticked and select **Save**.

Students can now choose the program until the day before it starts. To stop new applications, untick
**Active**. Programs are never deleted, because old applications refer to them.

The fee is not charged automatically. Post it for each student (section 6).

If you change the dates later, the next nightly check compares every certificate with the new dates.

## 2. Create or edit a questionnaire (EA Admin)

1. Open **Programs and forms**, then **Questionnaires**.
2. Select **Add questionnaire**, or open the version marked active to change it.
3. Edit the questions in the **Schema** box.
4. Tick the program types that need it. Tick **Required** if students cannot submit without it.
5. Keep **Active** ticked and select **Save**.

Each question looks like this. Put a comma between questions, but not after the last one.

```json
{"fields": [
  {"name": "lodging", "label": "Where will you stay?", "type": "textarea", "required": true},
  {"name": "visit", "label": "Health visit done?", "type": "choice",
   "choices": ["Yes", "No"], "required": true}
]}
```

| Part | Meaning |
|---|---|
| `name` | Short internal name. Lowercase letters, numbers, and underscores. No repeats. |
| `label` | What the student reads |
| `type` | `text`, `textarea` (long text), `date`, `number`, `boolean` (tick box), `choice` (pick one), `multichoice` (pick several) |
| `choices` | The options. Only for `choice` and `multichoice`. |
| `required` | `true` or `false` |

If something is wrong, the page names the question and nothing is saved.

**What versions mean.** Saving a change to the questions creates a new version. Students who already
answered keep their old answers with the old questions, and they still count as complete. Students who
have not answered yet see the new version. If everyone must answer a new question, create a separate
questionnaire for it.

## 3. Review and approve an application (EA Admin)

1. On the **Dashboard**, select **Submitted**, then open an application.
2. Select **Start review**. This locks the student's finished answers.
3. Read the answers, the insurance line, any red **Needs attention** box, and any advisor
   recommendation.
4. Choose one:
   - **Approve**.
   - **Return to student for changes**. The student can edit again. The portal does not send a
     message, so email them to say what to change.
5. After the trip, select **Mark as completed**.

The portal lets you approve an application that has open flags. Check with the Risk Officer first.

Only the student can withdraw an application, and withdrawing cannot be undone.

To give a student an advisor, use **Assign advisor** at the bottom of the application.

## 4. Check an insurance certificate (Risk Officer)

1. Open **Risk flags** and scroll to **Certificates to verify**. The oldest is first.
2. Select **Download** and compare the PDF with the company, policy number, and dates shown.
3. If they match, select **Verify**.
4. If they do not match, do not verify. Contact the student and ask for a new upload.

**Verify** is not offered if the dates do not cover the whole trip. If a student uploads a new
certificate, the new one counts and must be checked again.

## 5. Respond to a risk flag (Risk Officer)

| Flag | What to do |
|---|---|
| Insurance certificate missing | The student must upload one. Contact them if departure is close. |
| Insurance does not cover the whole trip | The student needs longer coverage and a new certificate. |
| Insurance not verified yet | Staff have not checked it for more than 7 days. Do section 4. |
| Questionnaire incomplete | The student must finish it. |

Flags close by themselves the night after the problem is fixed, so you usually do not need to close
them. To close one sooner, write a note and select **Resolve**. If the problem is still there, the flag
returns the next night. Resolving is not a way to waive a requirement.

Students get one email listing their problems, and no more than one reminder about the same problem
every 3 days.

## 6. Post a fee, payment, scholarship, or refund (EA Admin)

1. Open the application and select **Post an entry**.
2. Choose the type, type the amount in dollars, and write a note such as "Check 1042".
3. Check it, then select **Post entry**.

| Type | Use it for | What the student owes |
|---|---|---|
| Fee | Program charges | goes up |
| Student payment | Deposits and payments received | goes down |
| Scholarship | Awards | goes down |
| Refund to student | Money sent back to the student | goes up, toward $0.00 |
| Adjustment (owes more) or (owes less) | Fixing a mistake | up or down |

"Credit" means the office owes the student. A refund cannot be larger than the credit.

**Fixing a mistake.** Entries cannot be changed or deleted. Post an adjustment for the difference and
say why. Example: a fee was posted as $500.00 but should be $450.00. Post **Adjustment (student owes
less)** for $50.00 with the note "Fee entered as 500, should be 450".

## 7. Check the nightly job

The risk check runs at 2:00 a.m. To see if it ran, look at **Last reminder** on the **Risk flags** page,
or ask IT for the log. Each run writes one line:

`date=2026-12-16 checked=300 flagged=40 new_flags=0 emailed=0 email_failures=0 resolved=0`

Ask IT for help if there is no line for last night or if `email_failures` is not 0. IT can run it by
hand with `make risk`. Running it twice in a day is safe and does not send extra emails.

## 8. Refresh the Google Sheet

Ask IT to run `make sheets`. It replaces everything on the **Balances** tab, so do not type on that tab.
Use another tab for notes. The sheet shows student numbers, not names. If the sheet and the portal
differ, the portal is right.
