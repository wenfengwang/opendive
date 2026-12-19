from collections import Counter

from sd_server.native.layout import IGNORE, WAIT, Window


def shifted(window: Window):
    """Each target token is predicted by the position immediately preceding it."""
    pairs = [(i - 1, token) for i, token in enumerate(window.labels) if token != IGNORE]
    if not pairs or pairs[0][0] < 0:
        raise ValueError('no supervised next-token predictions')
    return tuple(zip(*pairs))


def category(line: str) -> str:
    if line == WAIT:
        return 'wait'
    return 'say' if line.startswith('say ') else 'command'


class Accuracy:
    def __init__(self):
        self.total = Counter()
        self.correct = Counter()
        self.token_count = self.token_correct = 0

    def record(self, line: str, exact: bool):
        kind = category(line)
        self.total[kind] += 1
        self.correct[kind] += int(exact)

    def teacher_forced(self, window: Window, predictions: list[int], encoder):
        start = 0
        for block in window.blocks[window.loss_from:]:
            if block.kind != 'target':
                continue
            end = start + len(block.ids)
            matches = sum(p == t for p, t in zip(predictions[start:end], block.ids, strict=True))
            self.token_correct += matches
            self.token_count += len(block.ids)
            line = encoder.tokenizer.decode(list(block.ids[:-len(encoder.end)]), clean_up_tokenization_spaces=False)
            self.record(line, matches == len(block.ids))
            start = end
        if start != len(predictions):
            raise ValueError('extra predictions')

    def report(self):
        counts = {name: dict(correct=self.correct[name], total=n, exact=self.correct[name] / n)
                  for name, n in self.total.items()}
        counts['all'] = dict(correct=self.correct.total(), total=self.total.total(),
                             exact=self.correct.total() / self.total.total())
        if self.token_count:
            counts['tokens'] = dict(correct=self.token_correct, total=self.token_count,
                                    exact=self.token_correct / self.token_count)
        return counts
