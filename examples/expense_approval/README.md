# Who reviews a travel expense?

Read [Willow Studio’s fictional policy](sources/policy.md) alongside the
[five rules](project.yaml). One `select_actions` node routes a claim.

| Claim | $99 | $100 | $101 |
| --- | --- | --- | --- |
| Documented business expense | Manager | Manager | Finance |
| Missing business receipt | Return | Return | Return |
| Personal expense | Reject | Reject | Reject |

At exactly $100, `manager-limit` allows manager review. If the claim is personal,
`block-review` denies both review routes at a higher priority. Only `reject` remains valid.

Run the build from the repository root.

```sh
uv run decision-forge build examples/expense_approval/project.yaml --locked-splits --output runs/expenses
```

Each of the three travel items gets all nine combinations of amount and status.
The [split lock](project.splits.lock.json) keeps each item in one split. Check
`runs/expenses/report.json` for 27 accepted episodes and zero rejected for lack
of a valid choice. A decision to reject a personal claim is a valid choice.
