# Explicit benchmark requests

Ordinary code pushes on `work/storage-next` run the quality workflow, not the
specialized performance matrix. To explicitly run an experiment before its
workflow exists on the default branch, create or update exactly one text file
named `<workflow-file-stem>.txt` in this directory and commit it to
`work/storage-next`. For example, `anchored-evidence.txt` selects only
`anchored-evidence.yml` (quality may also run). File contents are an operator
note, not executable inputs. Push defaults in the selected workflow apply.
Once the workflow is registered on main, workflow_dispatch can select its
inputs. No automatic main merge is implied.

Use standard GitHub-hosted runners. Check the chosen workflow's default size,
resource needs and prior CI before requesting it. In particular the two
million-action workflows default to 500,000 pairs, so do not modify their
markers casually. Do not commit secrets, large databases or runtime artifacts.
Preserve verified compact summaries before artifacts expire. Existing jobs and
historical billing are not affected by changing future triggers.
