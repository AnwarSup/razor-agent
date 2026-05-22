# Razor Agent Demo — VHS tape
# Run: vhs docs/demo/demo.tape
# Output: docs/demo/razor-demo.gif

Output docs/demo/razor-demo.gif

Set FontSize 18
Set FontFamily "JetBrains Mono"
Set Width 1200
Set Height 700
Set Theme "Dracula"
Set Padding 20
Set BorderRadius 10

Type "@(Enter)"

# Title
Sleep 500ms
Type "echo '═══════════════════════════════════════'" Enter
Sleep 200ms
Type "echo '  RAZOR AGENT — Autonomous Execution Runtime'" Enter
Sleep 200ms
Type "echo '  Provider-agnostic • Cost-aware • Self-healing'" Enter
Sleep 200ms
Type "echo '═══════════════════════════════════════'" Enter
Sleep 1s

# CLI Help
Type "razor --help" Enter
Sleep 3s

# Status
Type "razor status" Enter
Sleep 2s

# Providers
Type "razor providers" Enter
Sleep 3s

# Run task
Type "razor run 'summarize the codebase structure'" Enter
Sleep 5s

# Skills
Type "razor skills" Enter
Sleep 3s

# Doctor
Type "razor doctor" Enter
Sleep 3s

# API health
Type "curl -s http://localhost:8787/health | python3 -m json.tool" Enter
Sleep 3s

# Final message
Type "echo ''" Enter
Type "echo '═══════════════════════════════════════'" Enter
Type "echo '  Execute smarter. Pay less. Crystallize everything.'" Enter
Type "echo '  github.com/AnwarSup/razor-agent'" Enter
Type "echo '═══════════════════════════════════════'" Enter
Sleep 2s
