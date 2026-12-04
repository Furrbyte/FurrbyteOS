#include <QApplication>
#include <QHBoxLayout>
#include <QLabel>
#include <QLineEdit>
#include <QMainWindow>
#include <QNetworkAccessManager>
#include <QNetworkReply>
#include <QNetworkRequest>
#include <QPushButton>
#include <QRegularExpression>
#include <QSslError>
#include <QStatusBar>
#include <QTextBrowser>
#include <QToolBar>
#include <QUrl>
#include <QVBoxLayout>
#include <QWidget>

#include <memory>

namespace {

constexpr qint64 kMaxResponseBytes = 16 * 1024 * 1024;
constexpr qint64 kReadBufferSize = 256 * 1024;
constexpr qint64 kReadChunkBytes = 64 * 1024;

QUrl parseUserUrl(const QString &raw) {
    const QString input = raw.trimmed();
    if (input.isEmpty() || input == "about:furrbyte") {
        return QUrl("about:furrbyte");
    }
    if (input.startsWith("//")) {
        return QUrl::fromUserInput("https:" + input);
    }

    // Preserve any explicit hierarchical scheme (http://, https://, ftp://, file://, etc.)
    // so explicit http:// works and non-HTTP(S) schemes are rejected cleanly.
    static const QRegularExpression explicitHierarchicalScheme(
        QStringLiteral("^[A-Za-z][A-Za-z0-9+.-]*://"));
    if (explicitHierarchicalScheme.match(input).hasMatch()) {
        return QUrl::fromUserInput(input);
    }

    // Bare IPv6 literal such as [::1] or [::1]:8080/path -> default to https://
    if (input.startsWith('[')) {
        return QUrl::fromUserInput("https://" + input);
    }

    // Distinguish bare host:port (e.g. localhost:8080/path) from non-hierarchical schemes
    // (e.g. javascript:alert(1), data:text/html,..., mailto:user@example.com).
    const qsizetype firstSlash = input.indexOf('/');
    const qsizetype firstQuery = input.indexOf('?');
    const qsizetype firstHash = input.indexOf('#');
    qsizetype authorityEnd = input.size();
    for (const qsizetype pos : {firstSlash, firstQuery, firstHash}) {
        if (pos >= 0 && pos < authorityEnd) {
            authorityEnd = pos;
        }
    }

    const QString authorityCandidate = input.left(authorityEnd);
    const qsizetype colonIdx = authorityCandidate.indexOf(':');
    if (colonIdx >= 0) {
        const QString afterColon = authorityCandidate.mid(colonIdx + 1);
        static const QRegularExpression portDigits(QStringLiteral("^[0-9]{1,5}$"));
        if (!portDigits.match(afterColon).hasMatch()) {
            // Explicit non-hierarchical scheme (or malformed port); do not rewrite to https://
            return QUrl(input);
        }
    }

    return QUrl::fromUserInput("https://" + input);
}

} // namespace

class HtmlView : public QTextBrowser {
protected:
    QVariant loadResource(int, const QUrl &) override {
        return {};
    }
};

class FurrbyteBrowserWindow : public QMainWindow {
    Q_OBJECT
public:
    explicit FurrbyteBrowserWindow(const QString &initialUrl = QString(), QWidget *parent = nullptr)
        : QMainWindow(parent), nam_(new QNetworkAccessManager(this)) {
        setWindowTitle("Furrbyte Web Browser (Developer Alpha)");
        resize(1024, 720);

        auto *toolbar = addToolBar("Navigation");
        toolbar->setMovable(false);

        backBtn_ = new QPushButton("Back", this);
        fwdBtn_ = new QPushButton("Forward", this);
        reloadBtn_ = new QPushButton("Reload", this);
        homeBtn_ = new QPushButton("Home", this);
        urlBar_ = new QLineEdit(this);
        urlBar_->setPlaceholderText("Enter URL (defaults to https://)...");

        toolbar->addWidget(backBtn_);
        toolbar->addWidget(fwdBtn_);
        toolbar->addWidget(reloadBtn_);
        toolbar->addWidget(homeBtn_);
        toolbar->addWidget(urlBar_);

        view_ = new HtmlView;
        view_->setOpenLinks(false);
        setCentralWidget(view_);

        connect(backBtn_, &QPushButton::clicked, this, &FurrbyteBrowserWindow::goBack);
        connect(fwdBtn_, &QPushButton::clicked, this, &FurrbyteBrowserWindow::goForward);
        connect(reloadBtn_, &QPushButton::clicked, this, &FurrbyteBrowserWindow::reload);
        connect(homeBtn_, &QPushButton::clicked, this, [this]() { navigate("about:furrbyte"); });
        connect(urlBar_, &QLineEdit::returnPressed, this, [this]() {
            navigate(urlBar_->text().trimmed());
        });
        connect(view_, &QTextBrowser::anchorClicked, this, [this](const QUrl &link) {
            QUrl resolved = currentUrl_.isValid() ? currentUrl_.resolved(link) : link;
            navigate(resolved.toString());
        });

        updateNavButtons();
        if (!initialUrl.isEmpty()) {
            navigate(initialUrl);
        } else {
            navigate("about:furrbyte");
        }
    }

public slots:
    void showHome() {
        view_->setHtml(
            "<html><body style='font-family:DejaVu Sans,sans-serif;padding:24px;'>"
            "<h1>Furrbyte Linux Developer Alpha</h1>"
            "<p>Native Qt6 / Wayland lightweight HTTPS browser with OpenSSL TLS verification.</p>"
            "<ul>"
            "<li><a href='https://furrbyte.org'>Furrbyte Linux (https://furrbyte.org)</a></li>"
            "<li><a href='https://docs.furrbyte.org'>Furrbyte Documentation (https://docs.furrbyte.org)</a></li>"
            "<li><a href='https://repo.furrbyte.org'>Furrbyte Package Repository (https://repo.furrbyte.org)</a></li>"
            "</ul>"
            "</body></html>"
        );
        statusBar()->showMessage("Ready (about:furrbyte)");
    }

    void navigate(const QString &raw, bool pushHistory = true) {
        const QString trimmed = raw.trimmed();
        const bool home = trimmed.isEmpty() || trimmed == "about:furrbyte";
        const QUrl url = home ? QUrl("about:furrbyte") : parseUserUrl(trimmed);
        if (!home && (!url.isValid() || url.host().isEmpty() ||
                      (url.scheme() != "http" && url.scheme() != "https"))) {
            statusBar()->showMessage("Unsupported URL: " + trimmed);
            return;
        }
        if (pendingReply_) {
            auto *previous = pendingReply_;
            pendingReply_ = nullptr;
            previous->abort();
        }
        if (pushHistory && currentUrl_.isValid() && currentUrl_ != url) {
            backStack_.push_back(currentUrl_);
            fwdStack_.clear();
        }
        currentUrl_ = url;
        urlBar_->setText(url.toString());
        updateNavButtons();
        if (home) {
            showHome();
            return;
        }

        statusBar()->showMessage("Loading " + url.toString() + " ...");
        QNetworkRequest req(url);
        req.setTransferTimeout(15000);
        req.setAttribute(QNetworkRequest::RedirectPolicyAttribute, QNetworkRequest::NoLessSafeRedirectPolicy);
        req.setHeader(QNetworkRequest::UserAgentHeader, "FurrbyteBrowser/0.1 (Furrbyte Linux)");

        QNetworkReply *reply = nam_->get(req);
        reply->setReadBufferSize(kReadBufferSize);
        pendingReply_ = reply;

        struct ReplyState {
            QByteArray body;
            bool tooLarge = false;
            qint64 declaredLength = -1;
        };
        auto state = std::make_shared<ReplyState>();

        auto drainReply = [reply, state]() {
            if (state->tooLarge) {
                return;
            }
            while (reply->bytesAvailable() > 0) {
                const qint64 remaining = kMaxResponseBytes - state->body.size();
                const qint64 toRead = qMin<qint64>(kReadChunkBytes, remaining + 1);
                const QByteArray chunk = reply->read(toRead);
                if (chunk.isEmpty()) {
                    break;
                }
                if (chunk.size() > remaining) {
                    state->tooLarge = true;
                    state->body.clear();
                    state->body.squeeze();
                    reply->abort();
                    return;
                }
                state->body.append(chunk);
            }
        };

        connect(reply, &QNetworkReply::metaDataChanged, this, [this, reply, state]() {
            if (pendingReply_ != reply || state->tooLarge) {
                return;
            }
            const QVariant clHeader = reply->header(QNetworkRequest::ContentLengthHeader);
            if (clHeader.isValid()) {
                bool ok = false;
                const qint64 contentLength = clHeader.toLongLong(&ok);
                if (ok && contentLength > kMaxResponseBytes) {
                    state->tooLarge = true;
                    state->declaredLength = contentLength;
                    state->body.clear();
                    reply->abort();
                }
            }
        });

        connect(reply, &QNetworkReply::readyRead, this, [this, reply, drainReply]() {
            if (pendingReply_ != reply) {
                return;
            }
            drainReply();
        });

        connect(reply, &QNetworkReply::sslErrors, this, [this, reply](const QList<QSslError> &errors) {
            if (pendingReply_ != reply) {
                return;
            }
            QStringList msgs;
            for (const auto &e : errors) msgs << e.errorString();
            statusBar()->showMessage("TLS verification failed: " + msgs.join("; "));
        });

        connect(reply, &QNetworkReply::finished, this, [this, reply, state, drainReply]() {
            reply->deleteLater();
            if (pendingReply_ != reply) {
                return;
            }
            pendingReply_ = nullptr;
            const int status = reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt();
            const QString ct = reply->header(QNetworkRequest::ContentTypeHeader).toString();

            if (!state->tooLarge) {
                drainReply();
            }
            if (state->tooLarge) {
                const QString detail = state->declaredLength > 0
                    ? QString("Response Content-Length (%1 bytes) exceeds the %2 MiB safety limit.")
                          .arg(state->declaredLength)
                          .arg(kMaxResponseBytes / (1024 * 1024))
                    : QString("Response size exceeded the %1 MiB safety limit and was aborted.")
                          .arg(kMaxResponseBytes / (1024 * 1024));
                view_->setHtml(QString("<h2>Response Too Large</h2><p>%1</p>").arg(detail.toHtmlEscaped()));
                statusBar()->showMessage(detail);
                return;
            }
            if (reply->error() != QNetworkReply::NoError) {
                view_->setHtml(QString("<h2>Network Error</h2><p>%1</p>")
                                   .arg(reply->errorString().toHtmlEscaped()));
                statusBar()->showMessage(QString("Error (%1): %2").arg(status).arg(reply->errorString()));
                return;
            }
            currentUrl_ = reply->url();
            urlBar_->setText(currentUrl_.toString());
            const QString text = QString::fromUtf8(state->body);
            if (ct.contains("html", Qt::CaseInsensitive)) {
                view_->setHtml(text);
            } else {
                view_->setPlainText(text);
            }
            statusBar()->showMessage(QString("Loaded HTTP %1 (%2 bytes, %3)")
                                         .arg(status)
                                         .arg(state->body.size())
                                         .arg(ct.isEmpty() ? "text/plain" : ct));
        });
    }

    void goBack() {
        if (backStack_.isEmpty()) return;
        fwdStack_.push_back(currentUrl_);
        QUrl target = backStack_.takeLast();
        navigate(target.toString(), false);
    }

    void goForward() {
        if (fwdStack_.isEmpty()) return;
        backStack_.push_back(currentUrl_);
        QUrl target = fwdStack_.takeLast();
        navigate(target.toString(), false);
    }

    void reload() {
        navigate(currentUrl_.toString(), false);
    }

private:
    void updateNavButtons() {
        backBtn_->setEnabled(!backStack_.isEmpty());
        fwdBtn_->setEnabled(!fwdStack_.isEmpty());
    }

    QNetworkAccessManager *nam_;
    QNetworkReply *pendingReply_ = nullptr;
    QPushButton *backBtn_;
    QPushButton *fwdBtn_;
    QPushButton *reloadBtn_;
    QPushButton *homeBtn_;
    QLineEdit *urlBar_;
    QTextBrowser *view_;
    QUrl currentUrl_;
    QList<QUrl> backStack_;
    QList<QUrl> fwdStack_;
};

#include "main.moc"

int main(int argc, char *argv[]) {
    QApplication app(argc, argv);
    app.setApplicationName("furrbyte-browser");
    app.setOrganizationName("Furrbyte");
    QString initialUrl = (argc > 1) ? QString::fromLocal8Bit(argv[1]) : QString();
    FurrbyteBrowserWindow win(initialUrl);
    win.show();
    return app.exec();
}
