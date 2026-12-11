"""Select at most one verified Superpowers skill without network access."""

SKILLS = {'debug': 'systematic-debugging', 'test': 'test-driven-development',
          'review': 'requesting-code-review', 'verify': 'verification-before-completion'}
ENGINES = ('codex', 'claude-code')


def quality_skill(engine, intent, verified_skills=(), *, already_covered=False):
    if engine not in ENGINES or type(already_covered) is not bool:
        raise ValueError('invalid host or state')
    if not isinstance(verified_skills, (tuple, list, set, frozenset)):
        raise ValueError('verified skill list required')
    skill = SKILLS.get(intent)
    return skill if skill and skill in verified_skills and not already_covered else None


def main():
    import argparse
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('engine', choices=ENGINES)
    parser.add_argument('intent')
    parser.add_argument('--verified-skill', choices=tuple(SKILLS.values()), action='append', default=[])
    parser.add_argument('--already-covered', action='store_true')
    args = parser.parse_args()
    selected = quality_skill(
        args.engine, args.intent, args.verified_skill, already_covered=args.already_covered,
    )
    print(json.dumps({'skill': selected, 'executed': False}))


if __name__ == '__main__':
    main()
