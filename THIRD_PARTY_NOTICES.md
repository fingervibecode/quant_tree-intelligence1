# Third-party notices

## day-trader-skill (11 trading skills)

The 11SKILL intelligence center (`backend/app/services/skills11/`) adapts the methods of the eleven skills in
https://github.com/Jakeschincariol/day-trader-skill (commit 3d0f4ef6986f4984b7c6bd46f7ff4f87744c3abd). The code was
rewritten for QTI's architecture (async providers, shared database, paper trading only); the skills' rules,
thresholds and limits are kept where QTI uses them and documented in `docs/11SKILL.md`. The original broker skill's
order submission is not included: QTI only shows a disconnected paper ticket preview.

    MIT License
    
    Copyright (c) 2026 Jake Schincariol
    
    Permission is hereby granted, free of charge, to any person obtaining a copy
    of this software and associated documentation files (the "Software"), to deal
    in the Software without restriction, including without limitation the rights
    to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
    copies of the Software, and to permit persons to whom the Software is
    furnished to do so, subject to the following conditions:
    
    The above copyright notice and this permission notice shall be included in all
    copies or substantial portions of the Software.
    
    THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
    IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
    FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
    AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
    LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
    OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
    SOFTWARE.
