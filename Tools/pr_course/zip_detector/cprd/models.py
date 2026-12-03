"""Fisher Linear Discriminant, Gaussian Bayes classifiers and the 5 classical pipelines.

Every pipeline maps a raw HOG vector x to a real-valued drone score (higher = drone):
    z = (x - mu) / sigma                       (StandardScaler, fitted on train only)
    y = P^T z  or  y = w_FLD^T z  or  y = z    (projection, fitted on train only)
    s = SVM decision value  or  Bayes log-posterior ratio
"""
from __future__ import annotations

import numpy as np
from sklearn.decomposition import PCA
from sklearn.preprocessing import StandardScaler
from sklearn.svm import LinearSVC


class FisherLD:
    """Two-class Fisher Linear Discriminant.

    Maximises J(w) = (w^T S_B w) / (w^T S_W w) with
        S_B = (m1 - m0)(m1 - m0)^T,
        S_W = sum_k sum_{i in C_k} (x_i - m_k)(x_i - m_k)^T.
    Setting dJ/dw = 0 gives the generalised eigenproblem S_B w = lambda S_W w. Because S_B has
    rank 1 and S_B w is always parallel to (m1 - m0), the solution is
        w* ∝ S_W^{-1} (m1 - m0)
    (at most C-1 = 1 discriminant direction). For numerical stability we use a ridge
    S_W + lambda * (tr(S_W)/d) I and solve with a Cholesky factorisation.
    Binary LDA with a shared covariance yields the same direction; FLD is the
    projection, LDA additionally adds a Gaussian decision rule on top of it.
    """

    def __init__(self, reg=1e-3):
        self.reg = reg

    def fit(self, X, y):
        X = np.asarray(X, np.float64)
        y = np.asarray(y)
        X0, X1 = X[y == 0], X[y == 1]
        self.m0_, self.m1_ = X0.mean(0), X1.mean(0)
        D0, D1 = X0 - self.m0_, X1 - self.m1_
        Sw = D0.T @ D0 + D1.T @ D1
        d = Sw.shape[0]
        lam = self.reg * np.trace(Sw) / d
        Sw_r = Sw + lam * np.eye(d)
        L = np.linalg.cholesky(Sw_r)
        w = np.linalg.solve(L.T, np.linalg.solve(L, self.m1_ - self.m0_))
        w /= np.linalg.norm(w)
        self.w_ = w
        self.Sw_, self.lam_ = Sw, lam
        return self

    def transform(self, X):
        return (np.asarray(X) @ self.w_.astype(np.asarray(X).dtype))[:, None]

    def fisher_criterion(self, w=None):
        w = self.w_ if w is None else w
        dm = self.m1_ - self.m0_
        return float((w @ dm) ** 2 / (w @ self.Sw_ @ w))


class GaussianBayes:
    """Bayes classifier with Gaussian class-conditional densities.

    P(C_k | x) ∝ p(x | C_k) P(C_k),  p(x | C_k) = N(x; mu_k, Sigma_k).
    cov='shared' -> Sigma_0 = Sigma_1 = pooled covariance (linear boundary, = LDA);
    cov='class'  -> class-specific covariances (quadratic boundary, = QDA).
    Shrinkage: Sigma <- (1 - a) Sigma + a (tr(Sigma)/d) I to avoid singular matrices.
    score(x) = log P(C_1|x) - log P(C_0|x)  (log-posterior ratio).
    Priors P(C_k) are the training class frequencies.
    """

    def __init__(self, cov="shared", shrinkage=1e-2):
        self.cov, self.shrinkage = cov, shrinkage

    def _shrink(self, S):
        d = S.shape[0]
        return (1 - self.shrinkage) * S + self.shrinkage * np.trace(S) / d * np.eye(d)

    def fit(self, X, y):
        X = np.asarray(X, np.float64)
        y = np.asarray(y)
        self.means_, covs, self.log_prior_ = [], [], []
        for k in (0, 1):
            Xk = X[y == k]
            self.means_.append(Xk.mean(0))
            D = Xk - self.means_[-1]
            covs.append(D.T @ D / max(len(Xk) - 1, 1))
            self.log_prior_.append(np.log(len(Xk) / len(X)))
        if self.cov == "shared":
            n0, n1 = (y == 0).sum(), (y == 1).sum()
            pooled = ((n0 - 1) * covs[0] + (n1 - 1) * covs[1]) / (n0 + n1 - 2)
            covs = [pooled, pooled]
        self.chol_, self.logdet_ = [], []
        for S in covs:
            L = np.linalg.cholesky(self._shrink(S))
            self.chol_.append(L)
            self.logdet_.append(2 * np.log(np.diag(L)).sum())
        return self

    def log_likelihood(self, X, k):
        D = (np.asarray(X, np.float64) - self.means_[k]).T
        sol = np.linalg.solve(self.chol_[k], D)  # L^{-1}(x - mu)
        maha = (sol ** 2).sum(0)
        d = D.shape[0]
        return -0.5 * (maha + self.logdet_[k] + d * np.log(2 * np.pi))

    def decision_function(self, X):
        return (self.log_likelihood(X, 1) + self.log_prior_[1]) - (self.log_likelihood(X, 0) + self.log_prior_[0])

    def predict_proba(self, X):
        s = self.decision_function(X)
        p1 = 1 / (1 + np.exp(-np.clip(s, -50, 50)))
        return np.stack([1 - p1, p1], 1)


class KNNScorer:
    """k-nearest-neighbour classifier used as a non-parametric density-ratio estimate.

    score(y) = sum_{i in N_k(y)} w_i [c_i = drone] / sum_{i in N_k(y)} w_i,  w_i = 1 / ||y - y_i||
    i.e. a distance-weighted estimate of P(drone | y) (the classical k-NN posterior).
    Euclidean distance in the projected (PCA or FLD) space; brute-force search.
    """

    def __init__(self, k=15):
        self.k = k

    def fit(self, Y, y):
        from sklearn.neighbors import KNeighborsClassifier
        self.knn_ = KNeighborsClassifier(n_neighbors=self.k, weights="distance", algorithm="auto").fit(Y, y)
        return self

    def decision_function(self, Y):
        return self.knn_.predict_proba(Y)[:, list(self.knn_.classes_).index(1)]


METHODS = {
    "HOG+SVM": ("none", "svm"),
    "HOG+PCA+SVM": ("pca", "svm"),
    "HOG+FLD+SVM": ("fld", "svm"),
    "HOG+PCA+Bayes": ("pca", "bayes"),
    "HOG+FLD+Bayes": ("fld", "bayes"),
    "HOG+PCA+KNN": ("pca", "knn"),
    "HOG+FLD+KNN": ("fld", "knn"),
}


class Pipeline:
    def __init__(self, name, proj, clf, params, seed=0):
        self.name, self.proj_kind, self.clf_kind, self.params, self.seed = name, proj, clf, dict(params), seed

    def fit(self, X, y):
        self.scaler = StandardScaler().fit(X)
        Z = self.scaler.transform(X)
        if self.proj_kind == "pca":
            self.proj = PCA(n_components=self.params["pca_dim"], svd_solver="randomized", random_state=self.seed).fit(Z)
            Y = self.proj.transform(Z)
        elif self.proj_kind == "fld":
            self.proj = FisherLD(self.params["fld_reg"]).fit(Z, y)
            Y = self.proj.transform(Z)
        else:
            self.proj, Y = None, Z
        if self.clf_kind == "svm":
            self.clf = LinearSVC(C=self.params["C"], class_weight="balanced", dual="auto",
                                 max_iter=20000, random_state=self.seed).fit(Y, y)
        elif self.clf_kind == "knn":
            self.clf = KNNScorer(self.params["k"]).fit(Y, y)
        else:
            self.clf = GaussianBayes(self.params["cov"], self.params["shrinkage"]).fit(Y, y)
        self._compile()
        return self

    def _compile(self):
        """Pre-compute float32 matrices for fast batch scoring in the sliding-window detector."""
        mu = self.scaler.mean_.astype(np.float32)
        sd = self.scaler.scale_.astype(np.float32)
        if self.proj_kind == "pca":
            P = (self.proj.components_.T / sd[:, None]).astype(np.float32)
            b = (-(mu / sd) @ self.proj.components_.T - self.proj.mean_ @ self.proj.components_.T).astype(np.float32)
        elif self.proj_kind == "fld":
            P = (self.proj.w_[:, None] / sd[:, None]).astype(np.float32)
            b = (-(mu / sd) @ self.proj.w_[:, None]).astype(np.float32)
        else:
            P, b = None, None
        if self.clf_kind == "svm" and P is None:  # fold everything into one linear map
            w = self.clf.coef_.ravel() / sd
            self._lin = (w.astype(np.float32), np.float32(self.clf.intercept_[0] - (mu / sd) @ self.clf.coef_.ravel()))
        elif self.clf_kind == "svm":
            w = P @ self.clf.coef_.ravel().astype(np.float32)
            self._lin = (w, np.float32(b @ self.clf.coef_.ravel() + self.clf.intercept_[0]))
        else:
            self._lin = None
        self._P, self._b = P, b

    def project(self, X):
        """Raw HOG -> projected space (for visualisation)."""
        Z = self.scaler.transform(X)
        return Z if self.proj is None else self.proj.transform(Z)

    def score(self, X):
        X = np.asarray(X, np.float32)
        if self._lin is not None:
            return X @ self._lin[0] + self._lin[1]
        Y = X @ self._P + self._b
        return self.clf.decision_function(Y).astype(np.float32)

    def score_reference(self, X):
        """Slow sklearn-path score used in tests to validate the compiled fast path."""
        Y = self.project(X)
        return self.clf.decision_function(Y)


def param_grid(method, ccfg):
    proj, clf = METHODS[method]
    grid = [{}]
    if proj == "pca":
        dims = ccfg.get("knn_pca_dims", ccfg["pca_dims"]) if clf == "knn" else ccfg["pca_dims"]
        grid = [{"pca_dim": k} for k in dims]
    elif proj == "fld":
        grid = [{"fld_reg": r} for r in ccfg["fld_reg"]]
    out = []
    for g in grid:
        if clf == "svm":
            out += [{**g, "C": c} for c in ccfg["svm_C"]]
        elif clf == "knn":
            out += [{**g, "k": k} for k in ccfg["knn_k"]]
        else:
            out += [{**g, "cov": cv, "shrinkage": s} for cv in ccfg["bayes_cov"] for s in ccfg["bayes_shrinkage"]]
    return out
