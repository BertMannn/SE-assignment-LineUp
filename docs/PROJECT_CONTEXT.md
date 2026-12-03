# Project context

Source: LineUp report version (15). Text extracted from PDF; table alignment retained.

```text
1. System Description
Introduction. This section introduces LineUp, a mobile app designed to facilitate participation in
recreational group sports. The system aims to connect people who want to play sports with other
participants and find suitable sports activities in their area, reducing the coordination required to
find and join a game. LineUp was chosen because organizing recreational group sports can require
an existing network of players and coordination of participants, time, location, and facilities.

 System name                     LineUp

 Type of system                  Cross-platform mobile app

 Application domain              Sports / recreational activities

 Target users                    Recreational sports participants seeking casual group activities, and
                                 participating venue owners or managers who publish those activities

 Platform / technologies         React Native, Expo, TypeScript, Python, FastAPI, PostgreSQL, SQLAlchemy,
                                 Alembic, and Docker Compose.

Problem and motivation
Participating in recreational group sports often requires having enough people available at the same
time and access to a suitable place to play. People who do not already belong to a team, club, or
established group may therefore find it difficult to participate casually, even when they would like to
play. Organizing an activity independently can also involve finding participants, coordinating a time
and location, arranging a suitable facility, and potentially dividing its cost.
LineUp aims to lower these barriers by providing a central platform where people can find and
participate in recreational sports activities in their area. This can be particularly useful for people
who are new to a city, such as exchange students, or those who want to play sports occasionally
without committing to a permanent team or club. By reducing the need for an existing network of
players and simplifying the process of finding suitable activities, LineUp can make casual
participation in group sports more accessible.
Main features
LineUp will allow users to discover recreational sports activities published by participating sports
venues, based on factors such as sport, location, and time. Users will be able to view relevant
information about an activity and join activities that have available places. Activities will bring
together participants who want to play the same sport at a specified time and location.
Scope

In scope are casual, individual recreational sports activities published by participating venues that
players can discover and join through LineUp. Player-created activities, independent reservations of
public sports facilities, professional or competitive sports management, long-term team
management, leagues, tournaments, training programs, and coaching services are out of scope.

2. Stakeholders
Introduction. Stakeholders are individuals or organizations that affect or are affected by a software
system and therefore have an interest in its development or operation. For LineUp, stakeholders
were identified through group brainstorming by considering the system's end users, facility partners,
owners and operators, technical and support personnel, and external organizations. The following
table classifies these stakeholders and summarizes their interests, goals, and influence on the
system.


 ID           Stakeholder             Type                Interests / goals                        Influence

 SH-01        Players                 Primary             Discover and join recreational           High
                                                          sports activities based on sport,
                                                          location, and time; find other
                                                          participants; access clear activity
                                                          and cost information.

 SH-02        Venue owners /          Primary             Offer available sports facilities        High
              managers                                    through LineUp; manage facility
                                                          availability; attract participants
                                                          and receive compensation for
                                                          bookings.

 SH-03        Platform owner /        Secondary           Oversee platform operations,             High
              operator                                    attract and retain users and venue
                                                          partners, establish platform
                                                          policies, and maintain a sustainable
                                                          service.

 SH-04        Developers and          Secondary           Develop, test, maintain, and             High
              maintainers                                 improve the application; ensure its
                                                          reliability, security, and
                                                          maintainability.

 SH-05        Payment service         Secondary           Provide secure and reliable              Medium
              provider                                    payment processing and support
                                                          compliance with applicable
                                                          payment requirements.

 SH-06        Customer support        Secondary           Assist players and venue partners        Medium
              personnel                                   with activity, booking, payment,
                                                          and cancellation issues.

ID      Stakeholder   Type             Interests / goals                        Influence

SH-07   Venue staff   Indirect         Receive accurate information about       Low
                                       scheduled activities and facility
                                       usage to coordinate on-site
                                       operations and prepare facilities.

SH-08   Regulatory    Indirect         Ensure that the platform operates        High
        authorities                    in accordance with applicable data
                                       protection, consumer protection,
                                       and payment regulations.

3. Personas
Introduction. Personas are fictional user profiles that represent distinct goals, behaviors, needs, and
constraints within a system's target audience. They help guide design decisions by making user
needs more concrete and providing a foundation for requirements and use cases. For LineUp, five
personas were developed through group brainstorming and stakeholder analysis, representing
different recreational sports participants and a sports facility owner.


3.1 Persona 1: Derek — Exchange Student
 Name, age, Occupation          Derek, 22, Computer Science exchange student in Odense.

 Goal                           Find casual football matches on weekends without needing an established
                                team; meet other players; find games that are easy to reach.

 Behaviours & workflow          Spends weekdays attending classes and social activities. On weekends,
                                checks student groups and social media for football matches, asks
                                acquaintances if they know of available games, and joins when he finds an
                                opportunity.

 Context of use                 Uses his smartphone from his student accommodation or while traveling
                                around Odense. Usually searches for weekend activities during breaks or in
                                the evening.

 Expertise & Frequency          Comfortable with mobile applications but unfamiliar with local sports
                                facilities and booking procedures. Would use LineUp approximately once a
                                week.

 Frustrations / pain points     Does not know enough local players to organize a full match. Information
                                about games is scattered across different groups, and he often cannot tell
                                whether new participants are welcome.

 Constraints                    Relies on his bicycle and prefers locations within approximately 25 minutes
                                of central Odense. Has a limited student budget and does not own football
                                boots, so he prefers activities that do not require specialized equipment.

3.2 Persona 2: Henrik — Sports Facility Owner
 Name, age, Occupation        Henrik, 44, owner and manager of a recreational sports facility.

 Goal                         Make available courts easy for potential customers to discover; improve
                              facility utilization; reduce the time spent coordinating bookings and
                              resolving scheduling conflicts.

 Behaviours & workflow        Manages court schedules using a computer and occasionally his phone.
                              Reviews existing reservations, identifies available time slots, responds to
                              booking inquiries, and updates the schedule when reservations change.

 Context of use               Primarily works from the facility office using a desktop computer, with
                              occasional smartphone access while moving around the venue. His work is
                              frequently interrupted by customers and staff.

 Expertise & Frequency        Experienced in managing sports facilities and scheduling, but not
                              particularly interested in learning complicated software. Would use LineUp
                              regularly throughout the working day.

 Frustrations / pain points   Manually coordinating bookings across different channels takes time and
                              can cause errors. Empty courts represent lost revenue, while outdated
                              availability information can lead to double bookings and dissatisfied
                              customers.

 Constraints                  Facility availability can change unexpectedly. Booking information must
                              remain accurate, and routine operations should require minimal effort
                              because he also manages staff and customers.

3.3 Persona 3: Sophia — Busy Professional
 Name, age, Occupation        Sophia, 28, financial analyst.

 Goal                         Find recreational tennis or volleyball activities that fit her limited free time;
                              participate without extensive planning; understand the cost and
                              commitment before joining.

 Behaviours & workflow        Works full-time and usually plans recreational activities around her work
                              schedule. Checks available activities during lunch breaks or in the evening,
                              compares locations and starting times, and prefers activities she can join
                              without coordinating an entire group.

 Context of use               Uses her smartphone during short breaks at work, while commuting, or at
                              home. Often has only a few minutes to find an appropriate activity and
                              decide whether to participate.

 Expertise & Frequency        Confident with mobile applications and online booking services. Would use
                              LineUp one or two times per week, depending on her schedule.

 Frustrations / pain points   Finding activities that match her availability takes too much time. Unclear
                              participation costs, uncertain availability, and last-minute cancellations
                              make it difficult to plan around work.

 Constraints                  Has limited free time on weekdays and prefers activities close to her
                              workplace or home. Needs clear scheduling information and cannot commit
                              to activities requiring extensive coordination or unpredictable waiting times.

3.4 Persona 4: Totti — Experienced Local Player
 Name, age, Occupation        Totti, 38, engineer and recreational football player.

 Goal                         Find reliable football matches when his regular group is unavailable;
                              maintain a consistent playing routine; avoid activities that are likely to be
                              cancelled because of insufficient participants.

 Behaviours & workflow        Has lived in Odense for several years and regularly plays football with
                              friends. Coordinates through group chats, checks who is available, and looks
                              for alternative games when his usual group cannot gather enough players.

 Context of use               Primarily uses his smartphone at home after work or while traveling to a
                              match. Usually searches for activities within specific evening or weekend
                              time windows.

 Expertise & Frequency        Very comfortable with technology and familiar with local sports facilities.
                              Plays football once or twice per week and would use LineUp whenever his
                              regular group cannot organize a match.

 Frustrations / pain points   Group chats become difficult to manage when participants do not respond
                              or cancel at the last minute. He dislikes traveling to a match without
                              knowing whether enough players will attend.

 Constraints                  Has established preferences for playing times and locations because of work
                              and family commitments. Needs reliable participation information before
                              committing to an activity.

3.5 Persona 5: Sebastian — Visiting Tourist
 Name, age, Occupation        Sebastian, 36, marketing consultant visiting Odense from the United States.

 Goal                         Join a nearby recreational sports activity during his holiday without a
                              complicated registration process; meet local people through sports.

 Behaviours & workflow        Searches Google and travel websites for local recreational activities. Checks
                              locations, starting times, and participation conditions before deciding
                              whether to join. Prefers activities that welcome newcomers and do not
                              require club membership.

 Context of use               Uses his smartphone at his accommodation, while sightseeing, or on public
                              transport. Usually searches during short breaks of approximately two to five
                              minutes and expects to find relevant information quickly.

 Expertise & Frequency        Comfortable using mobile applications, maps, and online booking services.
                              Would likely use LineUp only once or twice during his visit.

 Frustrations / pain points   Finds it difficult to identify sports activities that welcome visitors. Local
                              websites may only provide information in Danish, and lengthy registration
                              processes discourage him from joining a one-time activity.

 Constraints                  Does not speak Danish and relies on public transport or walking. Needs
                              essential activity information in English, including location, participation
                              requirements, and any costs. Has limited time during his visit and prefers a
                              straightforward registration process.
```

