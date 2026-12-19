# Infinite · 100 upgrades

December 18, 2026 · [Verification and remaining checks](STATUS.md) · [Implementation plan](PLAN.md)

The section links open detailed notes on implementation, tests and remaining limitations. Each entry describes a change in this build. Tests with synthetic inputs do not establish real-world accuracy.

## [Notch and displays](Checks/Display.md)

1. Attach the notch to the physical top edge
2. Match the current menu-bar height
3. Keep the notch centered with a side Dock
4. Split controls around the camera cutout
5. Eliminate half-point drift on Retina handoff
6. Keep the compact tab above a separate session drawer
7. Pin to one display or follow the pointer
8. Hide the notch without losing the menu bar controls
9. Show microphone readiness, active work and requests for review
10. Keep large counts readable and expose exact totals to VoiceOver

## [Voice and turn detection](Checks/Voice.md)

11. Honor last-second cancellation or mute
12. Discard partial instructions whose qualifiers disappeared
13. Report dropped audio before submitting incomplete speech
14. Cancel obsolete microphone starts
15. Measure input across channels
16. Detect resumed speech in quieter rooms
17. Account for delayed transcript revisions
18. Allow more time after incomplete clauses
19. Recognize more exact navigation commands locally
20. Restore the reconnect budget after steady listening

## [Windows and multiple Infinites](Checks/Windows.md)

21. Verify app identity across process restarts
22. Check window state again immediately before moving it
23. Deduplicate repeated window picks
24. Handle windows that close during a move
25. Verify asynchronous state changes without sending the action twice
26. Keep a restoration handle after an uncertain dispatch
27. Reserve targets during moves across sessions
28. Reconcile manual unhide and quit events
29. Block operations on stale or busy sessions
30. Avoid constructing unused windows when switching or closing sessions

## [Composer and receipts](Checks/Composer.md)

31. Expand multiline command and reply fields
32. Keep controls reachable in short windows
33. Reflow examples and footer controls in narrow windows
34. Run a demo without switching your account
35. Show the complete submitted request
36. Start reading reviews or answers at the beginning
37. Prevent ambiguous approval shortcuts
38. Explain when desktop access is paused
39. Copy a complete answer with ⇧⌘C
40. Expand the receipt into usage, cost and latency details

## [Settings and permissions](Checks/Settings.md)

41. Navigate four settings pages with ⌘1 through ⌘4
42. Stack controls on narrow displays
43. Group permission checks and the running app path
44. Resume opted-in listening after a new microphone grant
45. Explain the selected speech timing
46. Show which account handles real submissions
47. Refresh conversation state after changing models or folders
48. Reject invalid budget edits
49. Replace a saved key without deleting it first
50. Clear unsaved secrets when leaving settings

## [Native graph](Checks/Graph.md)

51. Find filenames locally by a Unicode-aware fragment
52. Continue discovery beyond 50 objects
53. Distinguish a replaced file from an in-place edit
54. Keep recently used graph references available
55. Count lines across LF, CR and CRLF boundaries
56. Check for cancellation through scans and copy verification
57. Bind copy operations to an open destination directory
58. Clarify review for unusual names and linked paths
59. Exclude protected notes before limiting discovery results
60. Verify Notes identity and content in one adapter invocation

## [Host and session integrity](Checks/Host.md)

61. Bind approvals to a specific pending request
62. Revoke pending desktop approvals on parking
63. Accept answers only for open questions
64. Wake waiting tasks immediately on Stop
65. Combine redundant prewarming requests
66. Keep slow preparation out of the launch lock
67. Reuse prepared state on unchanged environment updates
68. Validate follow-up and provider handoffs
69. Handle malformed host messages and disconnects
70. Read recent history summaries from log boundaries

## [Browser tasks](Checks/Browser.md)

71. Read the visible main content first
72. Suppress field values on password-bearing accessibility snapshots
73. Refresh observations on navigation and scope changes
74. Bound the retained browser comparison state
75. Compare large outlines in linear time
76. Enforce the requested browser output budget
77. Reject ambiguous browser commands before opening a browser
78. Verify editable content after filling
79. Make browser waits interruptible
80. Clean up partial startup and preserve external browser ownership

## [ChatGPT subscription](Checks/Provider.md)

81. Share simultaneous model catalog requests
82. Bound discovery and validate catalog responses
83. Honor cancellation before pending provider calls
84. Limit account refresh to actual unauthorized responses
85. Prevent endpoint redirects for plan requests
86. Explain quota retry intervals
87. Reject out-of-order or mixed answer fragments
88. Validate final answers against the streamed text
89. Release completed streams promptly
90. Keep reported usage separate from estimated fields

## [Context and cost](Checks/Context.md)

91. Reuse token estimates for unchanged turns
92. Compact history in one pass
93. Preserve constraints and clarifications while folding turns
94. Check follow-up budgets before model calls
95. Apply image limits across the conversation
96. Keep partial observations from replacing complete evidence
97. Trim large minified outputs with visible markers
98. Include markers and joins in output limits
99. Preserve materially different log lines
100. Keep terminal state in JSON array samples
