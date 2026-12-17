# Steps only a person can do

Steps 1, 2, and 5 were done on 2026-12-16. Step 3, the usability test, is still to do, then step 4.

## 1. Set up Google access

1. Go to https://console.cloud.google.com, open the project menu at the top, and select **New project**.
   Name it `ea-portal` and create it.
2. With it selected, open **APIs & Services > Library**, find **Google Sheets API**, and select **Enable**.
3. Open **IAM & Admin > Service Accounts > Create service account**. Name it `ea-portal-sync`. It needs no
   project roles.
4. Open the new account, then **Keys > Add key > Create new key > JSON**. A file downloads.
5. Move it into this folder as `service_account.json`. It is in `.gitignore`. Check that this prints the
   file name:

   ```bash
   git check-ignore service_account.json
   ```

Some organizations block service account keys. If yours does, use a personal Google account.

## 2. Sync a real Google Sheet

1. Create a Google Sheet and rename the first tab to exactly `Balances`.
2. Select **Share**, paste the service account email (`client_email` in the JSON file), choose **Editor**.
3. Copy the sheet ID from its address, the part between `/d/` and `/edit`.
4. Put it in `.env`: `BALANCE_SHEET_ID=your-sheet-id`
5. Run the sync:

   ```bash
   make sheets
   ```

   Expect `Synced 300 balances to the Balances worksheet.` If it says `Google Sheets is not set up`, the key
   file or sheet ID is missing.
6. Compare a few rows with the portal, then save a screenshot as `docs/images/google-sheet.png`.

## 3. Run the usability test

1. Follow `docs/usability_test_protocol.md` with 5 people who have never seen the app.
2. Record what happened in `docs/usability_results.md` and set the `Participants completed:` line to the real
   number.
3. Fix the top problems, update `docs/student_user_guide.md`, and record the changes in the results file.
4. Run `make bench` so `results/RESUME_NUMBERS.md` picks up the number.

## 4. Check the screenshots

Screenshots of the demo data are already in the README and student guide. Retake any page you changed after
the usability test, and add the Google Sheet one to the README.

## 5. Publish

1. Create an empty public repository named `ea-portal` at https://github.com/new. Do not add a README.
2. Push:

   ```bash
   git remote add origin https://github.com/varun566/ea-portal.git
   ```
   ```bash
   git push -u origin main
   ```
3. Open the **Actions** tab and confirm the run is green. It passed on 2026-12-16.
