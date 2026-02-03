#!/usr/bin/env python3
"""
AI-Powered Log Compactor

Intelligently compress verbose logs, transcripts, or conversation histories
using Claude AI to preserve key information while reducing token/size.

Author: Claude Assistant (github.com/mik-tf)
License: MIT
"""

import os
import sys
import json
import argparse
from datetime import datetime
from pathlib import Path
from typing import List, Tuple, Optional

__version__ = "1.0.0"

# Token estimation (rough: ~4 chars per token)
def estimate_tokens(text: str) -> int:
    """Estimate token count from text length."""
    return len(text) // 4

class LogCompactor:
    """Main compaction engine using Claude AI."""

    def __init__(self, api_key: Optional[str] = None):
        """Initialize with optional API key (defaults to ANTHROPIC_API_KEY env var)."""
        self.api_key = api_key or os.environ.get('ANTHROPIC_API_KEY')
        if not self.api_key:
            raise ValueError("ANTHROPIC_API_KEY environment variable not set")

    def parse_sections(self, content: str, delimiter: str = '##') -> List[Tuple[str, str]]:
        """
        Parse log into time-ordered sections.

        Args:
            content: Full log text
            delimiter: Section header marker (default: '##')

        Returns:
            List of (header, content) tuples
        """
        sections = []
        current_section = []
        current_header = None

        for line in content.split('\n'):
            # Look for section headers (e.g., "## 22:37 UTC" or "## Section Name")
            if line.strip().startswith(delimiter) and len(line.strip()) > len(delimiter):
                if current_section and current_header:
                    sections.append((current_header, '\n'.join(current_section)))
                current_header = line.strip()
                current_section = [line]
            else:
                current_section.append(line)

        # Add final section
        if current_section and current_header:
            sections.append((current_header, '\n'.join(current_section)))

        return sections

    def summarize_section(self, content: str, max_tokens: int = 500) -> str:
        """
        Use Claude to summarize a log section.

        Args:
            content: Section text to summarize
            max_tokens: Maximum tokens for summary

        Returns:
            Compressed summary preserving key information
        """
        try:
            import anthropic
            client = anthropic.Anthropic(api_key=self.api_key)

            prompt = f"""Summarize this log section concisely while preserving:
- Key actions taken
- Important findings or insights
- Critical decisions
- Significant errors or warnings

Omit verbose details, redundant explanations, and routine operations.

Section to summarize:
{content}

Provide a concise 2-3 sentence summary:"""

            message = client.messages.create(
                model="claude-sonnet-4-5-20250929",
                max_tokens=max_tokens,
                messages=[{"role": "user", "content": prompt}]
            )

            return message.content[0].text.strip()

        except Exception as e:
            print(f"⚠ AI summarization failed: {e}", file=sys.stderr)
            # Fallback: extract first meaningful line
            lines = content.split('\n')
            for line in lines:
                if line.strip() and not line.startswith('#') and len(line.strip()) > 20:
                    return line.strip()[:200] + "..."
            return "[Section summarized]"

    def compact(
        self,
        content: str,
        keep_recent: int = 3,
        threshold_tokens: Optional[int] = None,
        force: bool = False
    ) -> Tuple[str, dict]:
        """
        Compact log content.

        Args:
            content: Full log text
            keep_recent: Number of recent sections to keep at full detail
            threshold_tokens: Only compact if content exceeds this (None = always compact)
            force: Force compaction even if under threshold

        Returns:
            Tuple of (compacted_content, stats_dict)
        """
        original_tokens = estimate_tokens(content)

        # Check threshold
        if threshold_tokens and not force and original_tokens < threshold_tokens:
            return content, {
                'compacted': False,
                'reason': 'under_threshold',
                'original_tokens': original_tokens
            }

        # Parse sections
        sections = self.parse_sections(content)

        if len(sections) < keep_recent + 2:
            return content, {
                'compacted': False,
                'reason': 'too_few_sections',
                'sections_found': len(sections),
                'original_tokens': original_tokens
            }

        # Determine split point
        split_point = len(sections) - keep_recent
        sections_to_compact = sections[:split_point]
        sections_to_keep = sections[split_point:]

        # Compact old sections
        compacted_summaries = []
        for header, section_content in sections_to_compact:
            summary = self.summarize_section(section_content)
            compacted_summaries.append(f"{header}\n{summary}\n")

        # Build new content
        header_line = content.split('\n')[0] if content.startswith('#') else ""

        new_content = f"""{header_line}

<!-- COMPACTED: {len(sections_to_compact)} sections summarized by AI -->
## Compacted History

{''.join(compacted_summaries)}

## Recent Activity (Full Detail)

{''.join(section_content for _, section_content in sections_to_keep)}
"""

        new_tokens = estimate_tokens(new_content)
        reduction_pct = ((original_tokens - new_tokens) / original_tokens) * 100 if original_tokens > 0 else 0

        return new_content, {
            'compacted': True,
            'original_tokens': original_tokens,
            'new_tokens': new_tokens,
            'reduction_percent': reduction_pct,
            'sections_compacted': len(sections_to_compact),
            'sections_kept_full': len(sections_to_keep)
        }


def main():
    parser = argparse.ArgumentParser(
        description='AI-powered log compaction using Claude',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s input.log                    # Compact if over 20K tokens
  %(prog)s input.log -o output.log      # Write to specific file
  %(prog)s input.log --force            # Force compaction
  %(prog)s input.log --keep 5           # Keep last 5 sections full
  %(prog)s input.log --threshold 10000  # Custom threshold

Environment:
  ANTHROPIC_API_KEY    Required: Your Anthropic API key
        """
    )
    parser.add_argument('input', help='Input log file to compact')
    parser.add_argument('-o', '--output', help='Output file (default: overwrite input with .backup)')
    parser.add_argument('-k', '--keep', type=int, default=3, help='Number of recent sections to keep full (default: 3)')
    parser.add_argument('-t', '--threshold', type=int, default=20000, help='Token threshold for auto-compaction (default: 20000)')
    parser.add_argument('-f', '--force', action='store_true', help='Force compaction even if under threshold')
    parser.add_argument('--dry-run', action='store_true', help='Show stats without writing')
    parser.add_argument('--version', action='version', version=f'%(prog)s {__version__}')

    args = parser.parse_args()

    # Read input
    input_path = Path(args.input)
    if not input_path.exists():
        print(f"✗ Input file not found: {input_path}", file=sys.stderr)
        sys.exit(1)

    content = input_path.read_text()

    # Compact
    try:
        compactor = LogCompactor()
        new_content, stats = compactor.compact(
            content,
            keep_recent=args.keep,
            threshold_tokens=args.threshold,
            force=args.force
        )
    except ValueError as e:
        print(f"✗ {e}", file=sys.stderr)
        sys.exit(1)

    # Display results
    print(f"=== Log Compactor v{__version__} ===")
    print(f"Input: {input_path}")
    print(f"Mode: {'DRY RUN' if args.dry_run else 'FORCE' if args.force else 'AUTO'}")
    print()

    if not stats['compacted']:
        reason_msg = {
            'under_threshold': f"Under threshold ({args.threshold} tokens)",
            'too_few_sections': f"Too few sections ({stats.get('sections_found', 0)})"
        }
        print(f"ℹ No compaction needed: {reason_msg.get(stats['reason'], stats['reason'])}")
        print(f"  Original: {stats['original_tokens']} tokens")
        sys.exit(0)

    print(f"✓ Compaction complete")
    print(f"  Original: {stats['original_tokens']} tokens")
    print(f"  New:      {stats['new_tokens']} tokens")
    print(f"  Saved:    {stats['reduction_percent']:.1f}%")
    print(f"  Sections: {stats['sections_compacted']} compacted, {stats['sections_kept_full']} kept full")

    # Write output
    if not args.dry_run:
        if args.output:
            output_path = Path(args.output)
        else:
            # Backup original and overwrite
            backup_path = input_path.with_suffix(input_path.suffix + '.backup')
            input_path.rename(backup_path)
            output_path = input_path
            print(f"  Backup:   {backup_path}")

        output_path.write_text(new_content)
        print(f"  Output:   {output_path}")
    else:
        print("  (Dry run - no files written)")


if __name__ == "__main__":
    main()
