#include <QApplication>
#include <QHBoxLayout>
#include <QLabel>
#include <QLineEdit>
#include <QMainWindow>
#include <QNetworkAccessManager>
#include <QNetworkReply>
#include <QNetworkRequest>
#include <QPushButton>
#include <QSslError>
#include <QStatusBar>
#include <QTextBrowser>
#include <QToolBar>
#include <QUrl>
#include <QVBoxLayout>
#include <QWidget>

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
        urlBar_->setPlaceholderText("Enter https:// or http:// URL...");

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
            "<li><a href='http://2.27.106.95:8080/metadata/timestamp.json'>Furrbyte Dev TUF Repo (timestamp.json)</a></li>"
            "<li><a href='https://example.com'>https://example.com (TLS check)</a></li>"
            "</ul>"
            "</body></html>"
        );
        statusBar()->showMessage("Ready (about:furrbyte)");
    }

    void navigate(const QString &raw, bool pushHistory = true) {
        const bool home = raw.isEmpty() || raw == "about:furrbyte";
        const QUrl url = home ? QUrl("about:furrbyte") : QUrl::fromUserInput(raw);
        if (!home && (!url.isValid() || (url.scheme() != "http" && url.scheme() != "https"))) {
            statusBar()->showMessage("Unsupported URL: " + raw);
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
        pendingReply_ = reply;
        connect(reply, &QNetworkReply::sslErrors, this, [this](const QList<QSslError> &errors) {
            QStringList msgs;
            for (const auto &e : errors) msgs << e.errorString();
            statusBar()->showMessage("TLS verification failed: " + msgs.join("; "));
        });
        connect(reply, &QNetworkReply::finished, this, [this, reply]() {
            reply->deleteLater();
            if (pendingReply_ != reply) {
                return;
            }
            pendingReply_ = nullptr;
            const int status = reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt();
            const QString ct = reply->header(QNetworkRequest::ContentTypeHeader).toString();
            if (reply->error() != QNetworkReply::NoError) {
                view_->setHtml(QString("<h2>Network Error</h2><p>%1</p>")
                                   .arg(reply->errorString().toHtmlEscaped()));
                statusBar()->showMessage(QString("Error (%1): %2").arg(status).arg(reply->errorString()));
                return;
            }
            currentUrl_ = reply->url();
            urlBar_->setText(currentUrl_.toString());
            const QByteArray body = reply->readAll();
            const QString text = QString::fromUtf8(body);
            if (ct.contains("html", Qt::CaseInsensitive)) {
                view_->setHtml(text);
            } else {
                view_->setPlainText(text);
            }
            statusBar()->showMessage(QString("Loaded HTTP %1 (%2 bytes, %3)")
                                         .arg(status)
                                         .arg(body.size())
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
