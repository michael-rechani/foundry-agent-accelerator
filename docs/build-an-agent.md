# Build an agent

1. **Pick a starting point.** Use the [minimal hosted agent](../hosted-agents/basic-responses-agent/README.md)
   if you want to work in code. If you already have the Lab, start from a
   [Lab template](agent-creation.md) instead.
2. **Make it yours.** Replace the sample instructions with your task and
   write a few example questions. The sample tools use example data; they
   don't connect to your systems.
3. **Check agent packaging locally.** From the repository root, run the command
   below. It runs offline bundle tests, not an agent conversation.
4. **Publish when ready.** Follow the [hosted deployment walkthrough](../hosted-agents/README.md#deployment-walkthrough)
   using your own Foundry project and model deployment. Get approval for
   publication and billable test calls. Then [evaluate your agent](experiments-own-agents.md).

```powershell
python -m unittest discover -s hosted-agents -p "test_bundle.py"
```

<details>
<summary>More options</summary>

- [Prepare and publish from the Lab](agent-creation.md#enable-publication).
- [Export or deploy a portable agent bundle](../hosted-agents/README.md#portable-agent-bundles).
- [Set up a private Azure environment](zero-to-first-reply.md).

</details>
