# Security policy

## Supported versions

Only the latest release (the Microsoft Store version and the `main` branch) gets security fixes.

## Reporting a vulnerability

- Please report privately through GitHub:
  [Report a vulnerability](https://github.com/cholakhyanerik/grooveborn/security/advisories/new).
- Don't open a public issue for a security problem.
- Include the version, your OS, the steps or a sample file that shows the problem, and what an attacker could do.
- We aim to answer within 7 days. The fix ships first; the details are published after the fixed version is out,
  with credit to you if you want it.

## In scope

- Opening a project (`.grooveborn`), MIDI, DAWproject or audio file that crashes Grooveborn, writes outside its
  folders, fills the disk or runs code.
- The VST3/CLAP plug-in hosts and the plug-in scanner.
- The Windows package (MSIX) and its capabilities.
- Secrets or private data in this repository or its history.

## Out of scope

- Bugs inside third-party plug-ins themselves (a plug-in is native code you choose to load).
- Problems that need an attacker who already controls your computer.

Grooveborn makes no network connections and collects no data ([privacy policy](https://grooveborn.cholakhyanerik.workers.dev/privacy/)).
