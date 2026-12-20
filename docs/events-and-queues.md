# Events and queues

When an administrator changes a plan (tier), several things must happen: every instance of the API
drops its cached plans, the change is written to the audit log, and the users of the plan get an
e-mail. `TierService` knows about none of them. It saves the plan and publishes an event.

```
PUT /api/tiers/{id} → TierService saves the plan → TierUpdated (in-process event)
   ├── TierEventForwarder → fanout exchange events.tiers → every instance clears its cache
   ├── TierAuditConsumer  → an entry in audit_logs
   └── TierEmailConsumer  → queue emails.plan-changed → worker → e-mail
                                        └── after 3 failed attempts: emails.plan-changed.dead
```

How to run the worker and the services is described in the [README](../README.md).

## Event or command

Two kinds of messages are used, and the difference decides how each one is delivered.

| | `TierUpdated` | `SendPlanChangedEmail` |
|---|---|---|
| **Kind** | event | command |
| **Name** | past tense: the plan *was updated* | imperative: *send* the e-mail |
| **Receiver** | anyone interested | exactly one worker |
| **Sender** | does not know who reacts | knows what must be done, but not which worker does it |
| **Content** | what changed (old and new values) and who changed it | everything needed to write one user's e-mail |

`TierUpdated` is an event because it states a fact that is already saved in the database. Several
independent actions depend on it, and a new one only needs a new consumer; the service stays the same.

`SendPlanChangedEmail` is a command because it asks for one precise action, done once for each user.
If every worker received it, the user would get the same e-mail several times. Sending is slow and
can fail, so it must not delay the administrator's request.

## The queues

![The RabbitMQ queues: a temporary one, the e-mail queue and its dead-letter queue](images/rabbitmq-queues.webp)

- `emails.plan-changed` holds the e-mail commands. It is durable (`D`), and rejected messages go to
  the dead-letter queue (`DLX`, `DLK`).
- `emails.plan-changed.dead` keeps the messages that could not be handled.
- `amq.gen-...` is the temporary queue of a running API instance. It is exclusive (`Excl`) and
  disappears when the instance stops.

## E-mail queue

**Several workers** share the queue (*competing consumers*): each message goes to only one of them.
With `prefetch_count=1`, a worker gets the next message only after it finished the current one, so
the split is not always equal: a faster worker handles more messages. With two consumers and six
messages, each handled three.

**Without a running worker**, the messages wait in the queue as *Ready* and the API answers as usual.
When a worker starts again, it handles them right away.

**If a worker stops before the acknowledgement**, the message it was handling is still *Unacked*. The
broker sees the closed connection, makes the message *Ready* again and gives it to another worker,
marked as `redelivered`. Nothing is lost, but if the e-mail had already left, the user gets it twice.

### Failed messages

The worker tries to send an e-mail three times, 5 seconds apart, then rejects the message. The broker
moves it to `emails.plan-changed.dead`. Here the mail server was stopped, and the messages were
kept; all of them are persistent.

![The dead-letter queue with four messages](images/rabbitmq-dead-letter-queue.webp)

The `x-death` header shows which queue the message came from (`emails.plan-changed`) and why it was
moved (`rejected`). The payload is the command itself.

![A dead-lettered message with its x-death header and payload](images/rabbitmq-dead-letter-message.webp)

## Broadcast events

Each API instance binds its own queue to the fanout exchange `events.tiers`, which copies every event
to all of them. With two instances running, the exchange has two bindings:

![The events.tiers exchange with one queue for each of the two instances](images/rabbitmq-fanout-exchange.webp)

**Why each instance has its own queue.** With a single queue of a fixed name, the exchange would put
one copy of the event in it and the instances would compete for that copy, like the e-mail workers.
Only one would clear its cache; the others would show the old plan until their entries expire (300
seconds by default). Sharing a queue is right for commands and wrong for events that everyone needs.

## Delivery guarantees

| | E-mail queue | Broadcast events |
|---|---|---|
| **Acknowledgement** | manual, after the e-mail was sent (`auto_ack=False`) | automatic, on delivery (`auto_ack=True`) |
| **Guarantee** | *at-least-once* | *at-most-once* |
| **What can go wrong** | an e-mail is sent twice | an event is lost |
| **Why it is acceptable** | a duplicate is better than a missing e-mail | the cached plans expire anyway |

A temporary queue disappears with its instance, so there would be nobody to deliver a missed event to
again. To make up for missed events, each instance also clears its cached plans whenever it
(re)connects to RabbitMQ.

## Message queue vs. publish/subscribe

| | Message queue (`emails.plan-changed`) | Publish/subscribe (`events.tiers`) |
|---|---|---|
| **Message** | command: `SendPlanChangedEmail` | event: `TierCreated`, `TierUpdated`, `TierDeleted` |
| **Received by** | one consumer | every subscriber |
| **Routing** | default exchange, straight to the queue | fanout exchange, one copy for each queue |
| **Queues** | one, durable, shared by the workers | one for each instance, temporary and exclusive |
| **Nobody is listening** | the messages wait | the event is lost |
| **One more instance** | shares the work | gets its own copy |
| **Handling fails** | three attempts, then the dead-letter queue | the error is logged |
| **Suited for** | work that must be done once | telling everyone interested |

## Storage delete queue

`DeleteStoredObjects` is a command too: the objects of deleted files must be removed once, by one
worker. The rows are already deleted when it is sent, so the user sees the change at once and only
the space in MinIO is freed later.

```
DELETE a file, folder, bucket or account → rows deleted and committed
   └── StoredObjectRemover → queue storage.delete-objects → storage worker → MinIO
                                        └── after 3 failed attempts: storage.delete-objects.dead
```

Unlike the e-mails, nothing is lost while RabbitMQ is down: `StoredObjectRemover` then deletes the
objects itself, in the request.

## When RabbitMQ is down

The plan is still saved and the audit entry is still written, because a failing consumer does not
stop the others. The e-mails for that change are not sent, since their commands never reached the
queue. The instance that made the change clears its cached plans at once; the other instances may
show the old plan until they reconnect or their entries expire. The objects of deleted files are
removed directly by the API instead of through the queue.

A *transactional outbox* would remove this limitation: the commands would be saved in the database, in
the same transaction as the plan, and sent to the broker afterwards.
