import { Fragment, useCallback, useEffect, useState } from 'react';
import { api, createIdempotencyKey } from './api.js';

function formatTime12(timeStr) {
  if (!timeStr) return '';
  const [hourStr, minute = '00'] = timeStr.split(':');
  const hour = Number(hourStr);
  if (Number.isNaN(hour)) return timeStr;
  const period = hour >= 12 ? 'PM' : 'AM';
  const hour12 = hour % 12 || 12;
  return `${hour12}:${minute} ${period}`;
}

function formatSlotRange(startTime, endTime) {
  return `${formatTime12(startTime)} - ${formatTime12(endTime)}`;
}

export default function BookingPage({ user, onLogout }) {
  const [filters, setFilters] = useState({
    specializations: [],
    locations: [],
    dates: [],
  });

  const [specialization, setSpecialization] = useState('');
  const [location, setLocation] = useState('');
  const [searchText, setSearchText] = useState('');
  const [selectedDate, setSelectedDate] = useState('');
  const [page, setPage] = useState(1);

  const [doctorResult, setDoctorResult] = useState({
    items: [],
    total: 0,
    page: 1,
    total_pages: 1,
  });
  const [loadingDoctors, setLoadingDoctors] = useState(false);

  const [selectedDoctorId, setSelectedDoctorId] = useState(null);
  const [slotPayload, setSlotPayload] = useState(null);
  const [loadingSlots, setLoadingSlots] = useState(false);
  const [selectedSlot, setSelectedSlot] = useState(null);
  const [reason, setReason] = useState('');
  const [bookingBusy, setBookingBusy] = useState(false);

  const [historyFilter, setHistoryFilter] = useState('');
  const [bookings, setBookings] = useState([]);
  const [loadingBookings, setLoadingBookings] = useState(false);
  const [actionBusyId, setActionBusyId] = useState(null);

  const [rescheduleTarget, setRescheduleTarget] = useState(null);
  const [rescheduleDate, setRescheduleDate] = useState('');
  const [rescheduleSlots, setRescheduleSlots] = useState([]);
  const [loadingRescheduleSlots, setLoadingRescheduleSlots] = useState(false);

  const [dialog, setDialog] = useState(null);

  useEffect(() => {
    let active = true;
    api
      .getFilters()
      .then((data) => {
        if (!active) return;
        setFilters(data);
        if (data.dates.length > 0) {
          setSelectedDate((prev) => prev || data.dates[0]);
        }
      })
      .catch((err) => {
        if (active) setDialog({ type: 'error', text: err.message });
      });
    return () => {
      active = false;
    };
  }, []);

  const fetchDoctors = useCallback(async () => {
    if (!selectedDate) return;
    setLoadingDoctors(true);
    try {
      const data = await api.searchDoctors({
        specialization,
        location,
        search: searchText.trim(),
        date: selectedDate,
        page,
        page_size: 10,
      });
      setDoctorResult(data);
      setSelectedDoctorId((prev) => {
        if (prev && data.items.some((d) => d.id === prev)) return prev;
        return data.items[0]?.id ?? null;
      });
    } catch (err) {
      setDialog({ type: 'error', text: err.message });
    } finally {
      setLoadingDoctors(false);
    }
  }, [specialization, location, searchText, selectedDate, page]);

  useEffect(() => {
    fetchDoctors();
  }, [fetchDoctors]);

  const fetchSlots = useCallback(async () => {
    if (!selectedDoctorId || !selectedDate) {
      setSlotPayload(null);
      return;
    }
    setLoadingSlots(true);
    try {
      const data = await api.getDoctorSlots(selectedDoctorId, selectedDate);
      setSlotPayload(data);
      setSelectedSlot((prev) => {
        if (!prev) return null;
        const fresh = data.slots.find((s) => s.id === prev.id);
        return fresh && fresh.status === 'AVAILABLE' ? fresh : null;
      });
    } catch (err) {
      setDialog({ type: 'error', text: err.message });
    } finally {
      setLoadingSlots(false);
    }
  }, [selectedDoctorId, selectedDate]);

  useEffect(() => {
    fetchSlots();
  }, [fetchSlots]);

  const fetchBookings = useCallback(async () => {
    setLoadingBookings(true);
    try {
      const rows = await api.listBookings(historyFilter);
      setBookings(rows);
    } catch (err) {
      setDialog({ type: 'error', text: err.message });
    } finally {
      setLoadingBookings(false);
    }
  }, [historyFilter]);

  useEffect(() => {
    fetchBookings();
  }, [fetchBookings]);

  async function refreshAll() {
    await Promise.all([fetchSlots(), fetchDoctors(), fetchBookings()]);
  }

  async function handleBook() {
    if (!selectedSlot) return;
    setBookingBusy(true);
    try {
      const res = await api.bookSlot(
        {
          slot_id: selectedSlot.id,
          reason,
          expected_version: selectedSlot.version,
        },
        createIdempotencyKey()
      );
      setDialog({
        type: 'success',
        text: `Booked ${res.booking.doctor_name} (${res.booking.slot_date}, ${formatSlotRange(res.booking.start_time, res.booking.end_time)}).`,
      });
      setReason('');
      setSelectedSlot(null);
      await refreshAll();
    } catch (err) {
      setDialog({ type: err.status === 409 ? 'warning' : 'error', text: err.message });
      await Promise.all([fetchSlots(), fetchDoctors()]);
    } finally {
      setBookingBusy(false);
    }
  }

  async function handleCancel(booking) {
    setActionBusyId(booking.id);
    try {
      await api.cancelBooking(booking.id, { expected_version: booking.version });
      setDialog({ type: 'success', text: 'Appointment cancelled.' });
      if (rescheduleTarget?.id === booking.id) {
        setRescheduleTarget(null);
      }
      await refreshAll();
    } catch (err) {
      setDialog({ type: err.status === 409 ? 'warning' : 'error', text: err.message });
      await fetchBookings();
    } finally {
      setActionBusyId(null);
    }
  }

  async function openReschedule(booking, dateOverride) {
    const targetDate = dateOverride || booking.slot_date;
    setRescheduleTarget(booking);
    setRescheduleDate(targetDate);
    setLoadingRescheduleSlots(true);
    try {
      const data = await api.getDoctorSlots(booking.doctor_id, targetDate);
      setRescheduleSlots(
        data.slots.filter((s) => s.status === 'AVAILABLE' && s.id !== booking.slot_id)
      );
    } catch (err) {
      setDialog({ type: 'error', text: err.message });
    } finally {
      setLoadingRescheduleSlots(false);
    }
  }

  async function handleReschedule(booking, newSlot) {
    setActionBusyId(booking.id);
    try {
      const res = await api.rescheduleBooking(booking.id, {
        new_slot_id: newSlot.id,
        expected_booking_version: booking.version,
        expected_slot_version: newSlot.version,
      });
      setDialog({
        type: 'success',
        text: `Rescheduled to ${res.booking.slot_date}, ${formatSlotRange(res.booking.start_time, res.booking.end_time)}.`,
      });
      setRescheduleTarget(null);
      await refreshAll();
    } catch (err) {
      setDialog({ type: err.status === 409 ? 'warning' : 'error', text: err.message });
      await openReschedule(booking, rescheduleDate);
      await fetchBookings();
    } finally {
      setActionBusyId(null);
    }
  }

  function resetFilters() {
    setSpecialization('');
    setLocation('');
    setSearchText('');
    setPage(1);
  }

  return (
    <div>
      <header className="header">
        <div className="header-inner">
          <h1>Doctor Appointment Booking</h1>
          <div className="header-user">
            <span>{user.name}</span>
            <button type="button" className="btn btn-sm" onClick={onLogout}>
              Logout
            </button>
          </div>
        </div>
      </header>

      <main className="container">
        {dialog && (
          <div className="modal-backdrop" role="presentation">
            <div className="modal-box" role="alertdialog" aria-modal="true" aria-label="Notification">
              <p className="modal-text">{dialog.text}</p>
              <div className="modal-actions">
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  autoFocus
                  onClick={() => setDialog(null)}
                >
                  OK
                </button>
              </div>
            </div>
          </div>
        )}

        <section className="card">
          <div className="card-head">
            <h2>Search Doctors</h2>
            <span className="muted">{doctorResult.total} doctors</span>
          </div>

          <div className="filters-stack">
            <div className="search-row">
              <input
                type="search"
                className="input search-input"
                aria-label="Search doctor, specialization, or location"
                placeholder="Search doctor, specialization, or location..."
                value={searchText}
                onChange={(e) => {
                  setSearchText(e.target.value);
                  setPage(1);
                }}
              />
              <button type="button" className="btn" onClick={resetFilters}>
                Reset
              </button>
            </div>

            <div className="filters">
              <select
                className="select"
                aria-label="Specialization"
                value={specialization}
                onChange={(e) => {
                  setSpecialization(e.target.value);
                  setPage(1);
                }}
              >
                <option value="">All Specializations</option>
                {filters.specializations.map((spec) => (
                  <option key={spec} value={spec}>
                    {spec}
                  </option>
                ))}
              </select>

              <select
                className="select"
                aria-label="Location"
                value={location}
                onChange={(e) => {
                  setLocation(e.target.value);
                  setPage(1);
                }}
              >
                <option value="">All Locations</option>
                {filters.locations.map((loc) => (
                  <option key={loc} value={loc}>
                    {loc}
                  </option>
                ))}
              </select>

              <select
                className="select"
                aria-label="Date"
                value={selectedDate}
                onChange={(e) => {
                  setSelectedDate(e.target.value);
                  setPage(1);
                  setSelectedSlot(null);
                }}
              >
                {filters.dates.map((d) => (
                  <option key={d} value={d}>
                    {d}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="two-col">
            <div>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Doctor</th>
                      <th>Specialization</th>
                      <th>Location</th>
                      <th>Open</th>
                    </tr>
                  </thead>
                  <tbody>
                    {loadingDoctors && doctorResult.items.length === 0 ? (
                      <tr>
                        <td colSpan={4} className="muted">
                          Loading...
                        </td>
                      </tr>
                    ) : doctorResult.items.length === 0 ? (
                      <tr>
                        <td colSpan={4} className="muted">
                          No doctors found.
                        </td>
                      </tr>
                    ) : (
                      doctorResult.items.map((doc) => (
                        <tr
                          key={doc.id}
                          className={`clickable ${doc.id === selectedDoctorId ? 'row-selected' : ''}`}
                          onClick={() => {
                            setSelectedDoctorId(doc.id);
                            setSelectedSlot(null);
                          }}
                        >
                          <td>{doc.name}</td>
                          <td>{doc.specialization}</td>
                          <td>{doc.location}</td>
                          <td>
                            {doc.available_slots}/{doc.total_slots}
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>

              {doctorResult.total_pages > 1 && (
                <div className="pagination">
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={page <= 1}
                    onClick={() => setPage((p) => Math.max(1, p - 1))}
                  >
                    Previous
                  </button>
                  <span>
                    Page {doctorResult.page} of {doctorResult.total_pages}
                  </span>
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={page >= doctorResult.total_pages}
                    onClick={() => setPage((p) => p + 1)}
                  >
                    Next
                  </button>
                </div>
              )}
            </div>

            <div>
              <div className="card-head" style={{ marginBottom: 8 }}>
                <h2>Available Slots</h2>
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={fetchSlots}
                  disabled={!selectedDoctorId || loadingSlots}
                >
                  Refresh
                </button>
              </div>

              {!slotPayload ? (
                <p className="muted">Select a doctor to view slots.</p>
              ) : (
                <>
                  <p className="muted" style={{ margin: '0 0 10px' }}>
                    {slotPayload.doctor.name} &middot; {slotPayload.doctor.specialization} &middot;{' '}
                    {slotPayload.doctor.location} &middot; {slotPayload.date}
                  </p>

                  {slotPayload.slots.length === 0 ? (
                    <p className="muted">No upcoming slots left for this date.</p>
                  ) : (
                    <div className="slots-grid">
                      {slotPayload.slots.map((slot) => {
                        const isAvailable = slot.status === 'AVAILABLE';
                        const isSelected = selectedSlot?.id === slot.id;
                        const cls = slot.is_mine
                          ? 'mine'
                          : !isAvailable
                            ? 'booked'
                            : isSelected
                              ? 'selected'
                              : '';
                        const label = slot.is_mine ? 'Booked (You)' : isAvailable ? 'Available' : 'Booked';

                        return (
                          <button
                            key={slot.id}
                            type="button"
                            className={`slot-btn ${cls}`}
                            disabled={!isAvailable}
                            onClick={() => setSelectedSlot(isSelected ? null : slot)}
                          >
                            {formatSlotRange(slot.start_time, slot.end_time)}
                            <span className="slot-note">{label}</span>
                          </button>
                        );
                      })}
                    </div>
                  )}

                  {selectedSlot && (
                    <div className="confirm-bar">
                      <div>
                        Book <strong>{slotPayload.doctor.name}</strong> on {selectedSlot.slot_date}{' '}
                        at{' '}
                        <strong>
                          {formatSlotRange(selectedSlot.start_time, selectedSlot.end_time)}
                        </strong>
                      </div>
                      <div className="confirm-row">
                        <input
                          type="text"
                          className="input"
                          placeholder="Reason (optional)"
                          value={reason}
                          maxLength={250}
                          onChange={(e) => setReason(e.target.value)}
                        />
                        <button
                          type="button"
                          className="btn btn-primary"
                          disabled={bookingBusy}
                          onClick={handleBook}
                        >
                          {bookingBusy ? 'Booking...' : 'Confirm Booking'}
                        </button>
                      </div>
                    </div>
                  )}
                </>
              )}
            </div>
          </div>
        </section>

        <section className="card">
          <div className="card-head">
            <h2>Booking History</h2>
            <div className="filter-links">
              {[
                { value: '', label: 'All' },
                { value: 'CONFIRMED', label: 'Confirmed' },
                { value: 'CANCELLED', label: 'Cancelled' },
                { value: 'RESCHEDULED', label: 'Rescheduled' },
              ].map((tab) => (
                <button
                  key={tab.value || 'ALL'}
                  type="button"
                  className={`filter-link ${historyFilter === tab.value ? 'active' : ''}`}
                  onClick={() => setHistoryFilter(tab.value)}
                >
                  {tab.label}
                </button>
              ))}
            </div>
          </div>

          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Doctor</th>
                  <th>Specialization</th>
                  <th>Location</th>
                  <th>Date</th>
                  <th>Time</th>
                  <th>Status</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {loadingBookings && bookings.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="muted">
                      Loading...
                    </td>
                  </tr>
                ) : bookings.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="muted">
                      No bookings found.
                    </td>
                  </tr>
                ) : (
                  bookings.map((bk) => {
                    const isBusy = actionBusyId === bk.id;
                    const isRescheduling = rescheduleTarget?.id === bk.id;
                    return (
                      <Fragment key={bk.id}>
                        <tr>
                          <td>{bk.doctor_name}</td>
                          <td>{bk.specialization}</td>
                          <td>{bk.location}</td>
                          <td>{bk.slot_date}</td>
                          <td>
                            {formatSlotRange(bk.start_time, bk.end_time)}
                          </td>
                          <td>
                            <span className={`status-text status-${bk.status.toLowerCase()}`}>
                              {bk.status}
                            </span>
                          </td>
                          <td>
                            {bk.status === 'CONFIRMED' ? (
                              <div className="actions-cell">
                                <button
                                  type="button"
                                  className="btn btn-sm"
                                  disabled={isBusy}
                                  onClick={() =>
                                    isRescheduling ? setRescheduleTarget(null) : openReschedule(bk)
                                  }
                                >
                                  {isRescheduling ? 'Close' : 'Reschedule'}
                                </button>
                                <button
                                  type="button"
                                  className="btn btn-danger btn-sm"
                                  disabled={isBusy}
                                  onClick={() => handleCancel(bk)}
                                >
                                  Cancel
                                </button>
                              </div>
                            ) : (
                              <span className="muted">-</span>
                            )}
                          </td>
                        </tr>
                        {isRescheduling && (
                          <tr>
                            <td colSpan={7} className="reschedule-box">
                              <div
                                style={{
                                  display: 'flex',
                                  alignItems: 'center',
                                  gap: 10,
                                  marginBottom: 8,
                                  flexWrap: 'wrap',
                                }}
                              >
                                <span>Select new slot:</span>
                                <select
                                  className="select"
                                  style={{ width: 'auto' }}
                                  value={rescheduleDate}
                                  onChange={(e) => openReschedule(bk, e.target.value)}
                                >
                                  {filters.dates.map((d) => (
                                    <option key={d} value={d}>
                                      {d}
                                    </option>
                                  ))}
                                </select>
                              </div>
                              {loadingRescheduleSlots ? (
                                <span className="muted">Loading slots...</span>
                              ) : rescheduleSlots.length === 0 ? (
                                <span className="muted">No other slots available on this date.</span>
                              ) : (
                                <div className="slots-grid">
                                  {rescheduleSlots.map((slot) => (
                                    <button
                                      key={slot.id}
                                      type="button"
                                      className="slot-btn"
                                      disabled={isBusy}
                                      onClick={() => handleReschedule(bk, slot)}
                                    >
                                      {formatSlotRange(slot.start_time, slot.end_time)}
                                    </button>
                                  ))}
                                </div>
                              )}
                            </td>
                          </tr>
                        )}
                      </Fragment>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </section>
      </main>
    </div>
  );
}
