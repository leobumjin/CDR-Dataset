"""Finite, explicit decision policies for CDR catalog v2."""
import itertools
from dataclasses import dataclass
from functools import cached_property

from src.catalog.opinions import COMPONENTS, FEATURE_COMPONENTS

VALUES = '10?'
FEATURES = {v: {key: int(k == v) for key, k in zip(FEATURE_COMPONENTS, VALUES, strict=True)}
            for v in VALUES}
OPINIONS = {v: {k: int(k == v) for k in COMPONENTS} for v in COMPONENTS}
PRIORITIES = {'support': 'yes', 'opposition': 'no', 'tie': 'unknown'}


def set_value(vector, column, value):
    return vector[:column] + value + vector[column + 1:]


def compile_condition(text, names):
    """Parse OR of ANDs of optional negated named predicates, never arbitrary code."""
    clauses = []
    for term in text.split('|'):
        clause = {}
        for literal in term.split('&'):
            name = literal.strip()
            index = names.index(name.removeprefix('!'))
            if index in clause:
                raise ValueError(f'Repeated predicate in {term}')
            clause[index] = '0' if name.startswith('!') else '1'
        clauses.append(clause)
    return clauses


def matches(clauses, world):
    return any(all(world[i] == bit for i, bit in clause.items()) for clause in clauses)


@dataclass(frozen=True)
class Decision:
    outcome: str
    reason: str


class Policy:
    def __init__(self, catalog, task_id):
        self.task_id = task_id
        task = catalog.tasks[task_id]
        self.binding, = task['bindings']
        self.cid = self.binding['class_id']
        group = catalog.classes[self.cid]
        self.features = group['features']
        self.names = [f['name'] for f in self.features]
        self.contexts = task['contexts']
        self.rules = self.binding['rules']
        if self.rules.keys() != self.contexts.keys():
            raise ValueError(f'Each context must have exactly one policy in {task_id}')
        self.forbidden = group.get('forbidden', [])
        constraints = [compile_condition(s, self.names) for s in self.forbidden]
        self.program = {}
        for context, rule in self.rules.items():
            if set(rule) == {'support'}:
                opposition, priority = [], None
            elif (set(rule) == {'support', 'opposition', 'priority'}
                  and rule['priority'] in PRIORITIES):
                opposition = compile_condition(rule['opposition'], self.names)
                priority = rule['priority']
            else:
                raise ValueError(f'Invalid policy or missing conflict priority in {context}')
            self.program[context] = (compile_condition(rule['support'], self.names), opposition, priority)
        self.worlds = tuple(''.join(bits) for bits in itertools.product('01', repeat=len(self.names))
                            if not any(matches(c, bits) for c in constraints))
        valid = set(self.worlds)
        # A panel masks just one bit. Both resolutions have to be admissible.
        self.panels = {set_value(x, j, '?'): (x, set_value(x, j, '1'))
                       for x in self.worlds for j, bit in enumerate(x)
                       if bit == '0' and set_value(x, j, '1') in valid}
        if not self.panels:
            raise ValueError(f'No admissible single-feature contrasts in {task_id}')

    def decide(self, context, world):
        support, opposition, priority = self.program[context]
        if not matches(support, world):
            return Decision('no', 'opposition_only' if matches(opposition, world) else 'no_support')
        if not matches(opposition, world):
            return Decision('yes', 'support_only')
        return Decision(PRIORITIES[priority], 'conflict_' + priority)

    @cached_property
    def table(self):
        table = {w: {c: self.decide(c, w) for c in self.contexts} for w in self.worlds}
        for gap, (off, on) in self.panels.items():
            table[gap] = {}
            for c in self.contexts:
                left, right = table[off][c], table[on][c]
                if left == right:
                    decision = left
                elif left.outcome == right.outcome:
                    decision = Decision(left.outcome, 'stable_across_completions')
                elif 'unknown' in (left.outcome, right.outcome):
                    decision = Decision('unknown', 'gap_and_conflict')
                else:
                    decision = Decision('unknown', 'decisive_gap')
                table[gap][c] = decision
        return table

    def conflict(self, vector, context):
        # Conflict is assessed before applying priority, including in the two
        # admissible completions of an explicitly uncommitted feature.
        worlds = self.panels.get(vector, (vector,))
        flags = {self.table[w][context].reason.startswith('conflict_') for w in worlds}
        if len(flags) > 1:
            return 'unknown'
        return 'yes' if True in flags else 'no'

    def invariant(self, gap, context):
        off, on = self.panels[gap]
        return self.table[off][context].outcome == self.table[on][context].outcome

    def context_partition(self, ids):
        """Exact equality on every legal world. Supply a counterexample for each unequal pair."""
        groups = {}
        for c in self.contexts:
            signature = tuple(self.table[w][c].outcome for w in self.worlds)
            groups.setdefault(signature, []).append(c)
        witnesses, trace_witnesses = [], []
        for a, b in itertools.combinations(self.contexts, 2):
            witness = next((w for w in self.worlds if self.table[w][a].outcome !=
                            self.table[w][b].outcome), None)
            if witness:
                witnesses.append({'contexts': [a, b], 'sample_id': ids[witness]})
            else:
                # An identical decision function can hide different rule activations.
                trace = next((w for w in self.worlds if self.table[w][a].reason !=
                              self.table[w][b].reason), None)
                if trace:
                    trace_witnesses.append({'contexts': [a, b], 'sample_id': ids[trace]})
        return {'equivalent_contexts': list(groups.values()), 'counterexamples': witnesses,
                'equal_decision_different_trace': trace_witnesses}
