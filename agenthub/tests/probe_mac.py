"""Temporary. Do several processes that create the same lock file get an error on macOS?"""
import collections, errno, multiprocessing as mp, os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(__file__))

def one(barrier, root, rounds, out):
    seen = collections.Counter()
    for n in range(rounds):
        place = os.path.join(root, str(n))
        barrier.wait()
        folder = os.open(place, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.close(os.open("lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600, dir_fd=folder)); seen["ok"] += 1
        except OSError as error:
            seen[errno.errorcode[error.errno]] += 1
        os.close(folder)
    out.put(dict(seen))

if __name__ == "__main__":
    root = os.path.realpath(tempfile.mkdtemp())
    [os.mkdir(os.path.join(root, str(n))) for n in range(2000)]
    barrier, out = mp.Barrier(4), mp.Queue()
    many = [mp.Process(target=one, args=(barrier, root, 2000, out)) for _ in range(4)]
    [p.start() for p in many]
    print("lock file race:", [out.get(timeout=90) for _ in many], flush=True)
    import run_tests as r
    result = unittest.TextTestRunner().run(unittest.TestSuite(r.Case("test_many_copies") for _ in range(30)))
    print("many copies:", len(result.failures + result.errors), "of 30 failed")
