# Project notes: Inventory alert service

## Architecture
A scheduled job reads inventory snapshots, compares them with forecast demand, and posts alerts to a chat channel.

## Trade-offs
We chose a nightly batch instead of streaming because data arrives once a day and batch was cheaper to run.

## Testing
Unit tests cover threshold logic; an integration test replays one week of sample data.
