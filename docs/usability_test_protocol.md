# Usability test protocol

Goal: find out whether someone who has never seen the portal can finish the three main student tasks
without help. Plan about 20 minutes for each person.

## Who

5 people who have never seen the portal or this guide. Classmates are fine.

## Before you start

1. Run `make up migrate`, then `make reseed` for fresh data, `make risk`, and `make run`.
2. Give each person a different account. The password is `demo-only-password`.

   | Person | Account |
   |---|---|
   | P1 | `student0029` |
   | P2 | `student0046` |
   | P3 | `student0097` |
   | P4 | `student0109` |
   | P5 | `student0192` |

   Each has an insurance certificate that ends too early. Confirm under **Risk flags** (account `risk`).
3. Put a sample PDF on the desktop. `media/coi/demo/sample.pdf` works. Nobody should use a real policy.
4. Open the sign-in page and have the student guide open in another tab.

## Consent (read aloud)

> Thank you for helping. I am testing the website, not you. I will write down how long each task takes
> and where you get stuck, but not your name. Please make up any details you type in. You can stop at any
> time. Is it OK to start?

Continue only if they say yes.

## Tasks (read aloud, one at a time)

1. **Submit an application.** "Apply for any program you have not applied for. Make up the answers. Use
   the PDF on the desktop as your insurance. Stop when it is submitted."
2. **Fix insurance.** "On your other application, there is a problem with your insurance. Find out what it
   is and fix it with a new certificate. Use the same PDF and choose dates that work."
3. **Find your balance.** "On that same application, tell me how much you owe, or whether you are owed
   money."

The flag in task 2 stays on the page until the next check. Run `make risk` afterwards to confirm it closes.

## What to measure

- **Without help:** yes only if you gave no hints. If they are stuck for 2 minutes, help and write no.
- **Time:** from when you finish reading the task to when they finish it.
- **Errors:** wrong page, error message, or wrong answer. Write what happened, not only a count.
- **Open question at the end:** "What was the most confusing part?"

Do not explain the site, point, or defend it. Ask people to think aloud.

## Results table

Record real results in [usability_results.md](usability_results.md), one row per person:

| Person | Task 1 without help? | Task 1 time | Task 2 without help? | Task 2 time | Task 3 without help? | Task 3 time | Errors seen |
|---|---|---|---|---|---|---|---|

Then fix the top problems, update the guide, and record what you changed.
